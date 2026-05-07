from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Sequence

import pandas as pd

from src.config import CSV_DATA_DIR
from src.data.base import DataProvider
from src.data.cleaning import normalize_ohlcv_frame
from src.data.db import MarketDB, get_market_db_path


class CSVDataError(RuntimeError):
    """Raised when local CSV market data cannot be loaded."""


class CSVDataProvider(DataProvider):
    """Local CSV daily data provider.

    Expected file layout: data/csv/{symbol}.csv by default.
    """

    def __init__(self, data_dir: Path | None = None, *, db_path: Path | None = None) -> None:
        self.data_dir = data_dir or CSV_DATA_DIR
        self.db_path = get_market_db_path(self.data_dir, db_path=db_path)
        self.market_db = MarketDB(self.db_path)

    def get_history(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
        *,
        adjust: str = "qfq",
        use_cache: bool = True,
    ) -> dict[str, pd.DataFrame]:
        if not symbols:
            raise ValueError("至少需要一个标的代码。")

        market_data: dict[str, pd.DataFrame] = {}
        errors: list[str] = []
        for symbol in symbols:
            try:
                market_data[symbol] = self.get_symbol_history(
                    symbol,
                    start_date,
                    end_date,
                    adjust=adjust,
                    use_cache=use_cache,
                )
            except Exception as exc:  # noqa: BLE001 - keep all symbol failures visible.
                errors.append(f"{symbol}: {exc}")

        if errors:
            raise CSVDataError("CSV 数据读取失败：" + "；".join(errors))
        return market_data

    def get_symbol_history(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        *,
        adjust: str = "qfq",
        use_cache: bool = True,
    ) -> pd.DataFrame:
        symbol = symbol.strip()
        if use_cache:
            try:
                cached = self.market_db.load_history(
                    symbol=symbol,
                    provider="csv",
                    adjust=adjust or "none",
                    start_date=pd.Timestamp(start_date),
                    end_date=pd.Timestamp(end_date),
                )
                if cached is not None:
                    return cached
            except Exception:
                # Local CSV remains the source of truth if the DuckDB cache is unavailable.
                pass

        if not self.data_dir.exists():
            raise CSVDataError(f"CSV 数据目录不存在: {self.data_dir}")
        csv_file = self.data_dir / f"{symbol}.csv"
        if not csv_file.exists():
            raise CSVDataError(f"CSV 文件不存在: {csv_file}")

        try:
            raw = pd.read_csv(csv_file)
        except Exception as exc:  # noqa: BLE001
            raise CSVDataError(f"CSV 文件读取失败: {csv_file}: {exc}") from exc

        try:
            df = normalize_ohlcv_frame(raw)
        except Exception as exc:  # noqa: BLE001
            raise CSVDataError(f"CSV 文件格式不合法: {csv_file}: {exc}") from exc

        start_ts = pd.Timestamp(start_date)
        end_ts = pd.Timestamp(end_date)
        filtered = df.loc[(df.index >= start_ts) & (df.index <= end_ts)]
        if filtered.empty:
            raise CSVDataError(f"{symbol} 在指定日期区间没有 CSV 行情。")
        if use_cache:
            try:
                self.market_db.upsert_frame(df, symbol=symbol, provider="csv", adjust=adjust or "none")
            except Exception:
                pass
        return filtered
