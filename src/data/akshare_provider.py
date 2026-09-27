from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Callable, Sequence
import time
import warnings

import pandas as pd

from src.config import CACHE_DIR
from src.data.base import DataProvider
from src.data.cleaning import clean_ohlcv_frame
from src.data.db import MarketDB, get_market_db_path
from src.data.daily_cache import DailyCache, completed_daily_date
from src.data.symbol_utils import AssetType, akshare_provider_id_for_symbol, detect_asset_type, normalize_symbol
from src.logging import get_logger


logger = get_logger(__name__)


class DataFetchError(RuntimeError):
    """Raised when a symbol cannot be fetched or cleaned."""


class AKShareETFProvider(DataProvider):
    """AKShare daily provider with shared, incremental SQLite cache."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        max_retries: int = 1,
        base_delay: float = 1.0,
        db_path: Path | None = None,
    ) -> None:
        self.cache_dir = cache_dir or CACHE_DIR
        self.db_path = get_market_db_path(self.cache_dir, db_path=db_path)
        self.market_db = MarketDB(self.db_path)
        self.daily_cache = DailyCache(self.db_path.with_name("daily.sqlite"))
        self.max_retries = int(max_retries)
        self.base_delay = float(base_delay)
        self.cache_dir.mkdir(parents=True, exist_ok=True)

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
                    symbol=symbol,
                    start_date=start_date,
                    end_date=end_date,
                    adjust=adjust,
                    use_cache=use_cache,
                )
            except Exception as exc:  # noqa: BLE001 - surface per-symbol failures clearly.
                errors.append(f"{symbol}: {exc}")

        if errors:
            raise DataFetchError("部分标的数据获取失败：" + "；".join(errors))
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
        symbol = normalize_symbol(symbol)
        if start_date > end_date:
            raise ValueError("开始日期不能晚于结束日期。")
        if adjust not in {"", "none", "qfq", "hfq"}:
            raise ValueError("复权方式必须为 none、qfq 或 hfq。")
        if detect_asset_type(symbol) == AssetType.UNKNOWN:
            raise ValueError(f"无法识别标的：{symbol}")
        end_date = min(end_date, completed_daily_date())
        if start_date > end_date:
            raise DataFetchError("指定区间尚无已完成的日线；收盘数据在上海时间 18:00 后更新。")
        adjust = "" if adjust == "none" else adjust
        if detect_asset_type(symbol) == AssetType.INDEX:
            adjust = ""
        provider_id = akshare_provider_id_for_symbol(symbol)
        fetch = lambda start, end: self._fetch_from_akshare(symbol, start, end, adjust)
        if use_cache:
            frame = self.daily_cache.history(symbol, provider_id, adjust or "none", start_date, end_date, fetch)
        else:
            frame = fetch(start_date, end_date)
        if frame.empty:
            raise DataFetchError(f"{symbol} 在指定区间没有可用行情。")
        return frame

    def _fetch_from_akshare(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        adjust: str,
    ) -> pd.DataFrame:
        try:
            import akshare as ak
        except ImportError as exc:
            raise ImportError("缺少 akshare，请先运行: pip install -r requirements.txt") from exc

        asset_type = detect_asset_type(symbol)
        if asset_type == AssetType.ETF:
            raw = self._fetch_with_retry(
                lambda: ak.fund_etf_hist_em(
                    symbol=symbol,
                    period="daily",
                    start_date=start_date.strftime("%Y%m%d"),
                    end_date=end_date.strftime("%Y%m%d"),
                    adjust=adjust,
                ),
                symbol=symbol,
            )
        elif asset_type == AssetType.STOCK:
            raw = self._fetch_with_retry(
                lambda: ak.stock_zh_a_hist(
                    symbol=symbol,
                    period="daily",
                    start_date=start_date.strftime("%Y%m%d"),
                    end_date=end_date.strftime("%Y%m%d"),
                    adjust=adjust,
                    timeout=15,
                ),
                symbol=symbol,
            )
        elif asset_type == AssetType.INDEX:
            raw = self._fetch_with_retry(
                lambda: ak.stock_zh_index_daily_em(
                    symbol=("sz" if symbol.startswith("399") else "sh") + symbol,
                    start_date=start_date.strftime("%Y%m%d"),
                    end_date=end_date.strftime("%Y%m%d"),
                ),
                symbol=symbol,
            )
        else:
            raise DataFetchError(f"无法识别标的类型: {symbol}")
        if raw is not None and raw.empty:
            return pd.DataFrame()
        try:
            frame = clean_ohlcv_frame(raw)
            return frame.loc[(frame.index >= pd.Timestamp(start_date)) & (frame.index <= pd.Timestamp(end_date))]
        except Exception as exc:  # noqa: BLE001
            raise DataFetchError(f"{symbol} 行情清洗失败: {exc}") from exc

    def _fetch_with_retry(
        self,
        fetch_fn: Callable[[], pd.DataFrame],
        *,
        symbol: str,
        max_retries: int | None = None,
        base_delay: float | None = None,
    ) -> pd.DataFrame:
        """Call AKShare with simple exponential backoff for transient failures."""
        retries = self.max_retries if max_retries is None else int(max_retries)
        delay = self.base_delay if base_delay is None else float(base_delay)
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                return fetch_fn()
            except ValueError:
                raise
            except (ConnectionError, TimeoutError, OSError, RuntimeError) as exc:
                last_exc = exc
                if attempt >= retries:
                    break
                wait_seconds = delay * (2**attempt)
                warnings.warn(
                    f"AKShare 获取 {symbol} 失败，{wait_seconds:.1f}s 后重试 "
                    f"({attempt + 1}/{retries}): {exc}",
                    RuntimeWarning,
                    stacklevel=2,
                )
                time.sleep(wait_seconds)
        if last_exc is not None:
            raise last_exc
        return fetch_fn()
