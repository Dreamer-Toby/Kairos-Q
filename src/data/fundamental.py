from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Sequence
import warnings

import pandas as pd

from src.data.akshare_provider import AKShareETFProvider
from src.data.db import MarketDB, get_market_db_path
from src.data.symbol_utils import normalize_symbol


FUNDAMENTAL_COLUMNS = ["symbol", "date", "pe_ttm", "pb", "market_cap", "circulating_cap", "provider", "fetched_at", "available_at"]


@dataclass(frozen=True)
class FundamentalRecord:
    symbol: str
    date: str
    pe_ttm: float | None
    pb: float | None
    market_cap: float | None
    circulating_cap: float | None


class FundamentalDataStore:
    """DuckDB-backed fundamental metric storage."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.market_db = MarketDB(get_market_db_path(db_path=db_path))

    def save(self, frame: pd.DataFrame, *, provider: str = "akshare") -> int:
        normalized = normalize_fundamental_frame(frame, provider=provider)
        return self.market_db.upsert_fundamentals(normalized, provider=provider)

    def load(
        self,
        symbols: Sequence[str] | None = None,
        *,
        start_date: date | str | pd.Timestamp | None = None,
        end_date: date | str | pd.Timestamp | None = None,
    ) -> pd.DataFrame:
        return self.market_db.load_fundamentals([normalize_symbol(symbol) for symbol in symbols] if symbols else None, start_date=start_date, end_date=end_date)

    def latest_as_of(self, symbols: Sequence[str], as_of_date: date | str | pd.Timestamp) -> pd.DataFrame:
        return self.market_db.latest_fundamentals_as_of([normalize_symbol(symbol) for symbol in symbols], as_of_date)


class AKShareFundamentalProvider:
    """Fetch A-share valuation metrics from AKShare and cache them in DuckDB."""

    def __init__(self, db_path: Path | str | None = None, *, max_retries: int = 3, base_delay: float = 1.0) -> None:
        self.store = FundamentalDataStore(db_path)
        self.retry_provider = AKShareETFProvider(max_retries=max_retries, base_delay=base_delay, db_path=db_path)

    def get_fundamentals(
        self,
        symbols: Sequence[str],
        start_date: date | str | pd.Timestamp | None = None,
        end_date: date | str | pd.Timestamp | None = None,
        *,
        use_cache: bool = True,
    ) -> pd.DataFrame:
        frames: list[pd.DataFrame] = []
        for symbol in symbols:
            normalized = normalize_symbol(symbol)
            cached = self.store.load([normalized], start_date=start_date, end_date=end_date) if use_cache else pd.DataFrame()
            if not cached.empty:
                frames.append(cached)
                continue
            fetched = self._fetch_symbol(normalized)
            if fetched.empty:
                continue
            filtered = _filter_dates(fetched, start_date, end_date)
            if use_cache:
                self.store.save(fetched, provider="akshare")
            if not filtered.empty:
                frames.append(filtered)
        if not frames:
            return pd.DataFrame(columns=FUNDAMENTAL_COLUMNS)
        return pd.concat(frames, ignore_index=True).sort_values(["symbol", "date"]).reset_index(drop=True)

    def _fetch_symbol(self, symbol: str) -> pd.DataFrame:
        try:
            import akshare as ak

            raw = self.retry_provider._fetch_with_retry(lambda: ak.stock_a_lg_indicator(symbol=symbol), symbol=symbol)
            return normalize_fundamental_frame(raw, symbol=symbol, provider="akshare")
        except Exception as exc:  # noqa: BLE001 - fundamental data must not block research workflows.
            warnings.warn(f"基本面数据获取失败: {symbol}: {exc}", RuntimeWarning, stacklevel=2)
            return pd.DataFrame(columns=FUNDAMENTAL_COLUMNS)


def normalize_fundamental_frame(
    raw: pd.DataFrame,
    *,
    symbol: str | None = None,
    provider: str = "akshare",
) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=FUNDAMENTAL_COLUMNS)
    frame = raw.copy()
    rename_map = {
        "日期": "date",
        "trade_date": "date",
        "股票代码": "symbol",
        "代码": "symbol",
        "pe": "pe_ttm",
        "PE": "pe_ttm",
        "市盈率": "pe_ttm",
        "市盈率TTM": "pe_ttm",
        "市盈率(TTM)": "pe_ttm",
        "pe_ttm": "pe_ttm",
        "pb": "pb",
        "PB": "pb",
        "市净率": "pb",
        "总市值": "market_cap",
        "total_mv": "market_cap",
        "market_cap": "market_cap",
        "流通市值": "circulating_cap",
        "circ_mv": "circulating_cap",
        "circulating_cap": "circulating_cap",
    }
    frame = frame.rename(columns=rename_map)
    frame.columns = [str(column).strip() for column in frame.columns]
    if "symbol" not in frame.columns:
        frame["symbol"] = normalize_symbol(symbol or "")
    if "date" not in frame.columns:
        return pd.DataFrame(columns=FUNDAMENTAL_COLUMNS)
    for column in ["pe_ttm", "pb", "market_cap", "circulating_cap"]:
        if column not in frame.columns:
            frame[column] = pd.NA
    frame["symbol"] = frame["symbol"].astype(str).map(normalize_symbol)
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame = frame.dropna(subset=["date"])
    for column in ["pe_ttm", "pb", "market_cap", "circulating_cap"]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame["provider"] = str(provider)
    frame["fetched_at"] = pd.Timestamp.now()
    if "available_at" in frame.columns:
        frame["available_at"] = pd.to_datetime(frame["available_at"], errors="coerce").fillna(frame["date"])
    else:
        frame["available_at"] = frame["date"]
    return frame[FUNDAMENTAL_COLUMNS].sort_values(["symbol", "date"]).reset_index(drop=True)


def _filter_dates(
    frame: pd.DataFrame,
    start_date: date | str | pd.Timestamp | None,
    end_date: date | str | pd.Timestamp | None,
) -> pd.DataFrame:
    result = frame.copy()
    if start_date is not None:
        result = result[result["date"] >= pd.Timestamp(start_date)]
    if end_date is not None:
        result = result[result["date"] <= pd.Timestamp(end_date)]
    return result.reset_index(drop=True)
