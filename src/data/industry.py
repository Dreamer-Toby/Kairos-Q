from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Sequence
import warnings

import pandas as pd

from src.data.akshare_provider import AKShareETFProvider
from src.data.db import MarketDB, get_market_db_path
from src.data.symbol_utils import normalize_symbol


INDUSTRY_COLUMNS = ["symbol", "industry_code", "industry_name", "effective_date", "provider", "fetched_at"]
UNCATEGORIZED_INDUSTRY = "未分类"


@dataclass(frozen=True)
class IndustryRecord:
    symbol: str
    industry_code: str
    industry_name: str
    effective_date: str


class IndustryDataStore:
    """DuckDB-backed industry classification storage."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.market_db = MarketDB(get_market_db_path(db_path=db_path))

    def save(self, frame: pd.DataFrame, *, provider: str = "akshare", fetched_at: datetime | None = None) -> int:
        normalized = normalize_industry_frame(frame, provider=provider, fetched_at=fetched_at)
        return self.market_db.upsert_industry_mapping(normalized, provider=provider, fetched_at=fetched_at)

    def load(
        self,
        symbols: Sequence[str] | None = None,
        *,
        effective_date: datetime | str | pd.Timestamp | None = None,
    ) -> pd.DataFrame:
        normalized_symbols = [normalize_symbol(symbol) for symbol in symbols] if symbols else None
        return self.market_db.load_industry_mapping(normalized_symbols, effective_date=effective_date)

    def latest_fetch_time(self, provider: str = "akshare") -> datetime | None:
        return self.market_db.latest_industry_mapping_fetch_time(provider=provider)


class IndustryProvider:
    """Fetch and cache A-share industry classifications.

    Industry data is optional research metadata. Fetch failures return safe
    `"未分类"` values instead of blocking factor analysis or UI pages.
    """

    def __init__(
        self,
        db_path: Path | str | None = None,
        *,
        cache_ttl_days: int = 7,
        max_retries: int = 3,
        base_delay: float = 1.0,
    ) -> None:
        self.store = IndustryDataStore(db_path)
        self.cache_ttl_days = int(cache_ttl_days)
        self.retry_provider = AKShareETFProvider(max_retries=max_retries, base_delay=base_delay, db_path=db_path)

    def get_industry_mapping(self, *, use_cache: bool = True, force_refresh: bool = False) -> dict[str, str]:
        cached = self.store.load()
        if use_cache and not force_refresh and not cached.empty and not self._cache_expired():
            return _mapping_from_frame(cached)
        fetched = self._fetch_industry_mapping()
        if fetched.empty:
            if not cached.empty:
                return _mapping_from_frame(cached)
            warnings.warn("行业分类数据不可用，返回未分类 fallback", RuntimeWarning, stacklevel=2)
            return {}
        self.store.save(fetched, provider="akshare")
        return _mapping_from_frame(fetched)

    def get_industry_for_symbol(
        self,
        symbol: str,
        date: datetime | str | pd.Timestamp | None = None,
        *,
        use_cache: bool = True,
    ) -> str:
        normalized = normalize_symbol(symbol)
        if use_cache:
            cached = self.store.load([normalized], effective_date=date)
            if not cached.empty:
                return str(cached.iloc[0]["industry_name"] or UNCATEGORIZED_INDUSTRY)
        mapping = self.get_industry_mapping(use_cache=use_cache)
        return mapping.get(normalized, UNCATEGORIZED_INDUSTRY)

    def refresh(self) -> int:
        fetched = self._fetch_industry_mapping()
        if fetched.empty:
            return 0
        return self.store.save(fetched, provider="akshare")

    def _cache_expired(self) -> bool:
        if self.cache_ttl_days <= 0:
            return True
        latest = self.store.latest_fetch_time(provider="akshare")
        if latest is None:
            return True
        return datetime.now() - latest > timedelta(days=self.cache_ttl_days)

    def _fetch_industry_mapping(self) -> pd.DataFrame:
        try:
            import akshare as ak

            fetchers = [
                lambda: ak.stock_board_industry_cons_ths(symbol="所有"),
                lambda: ak.stock_board_industry_name_em(),
            ]
            frames: list[pd.DataFrame] = []
            for fetch in fetchers:
                try:
                    raw = self.retry_provider._fetch_with_retry(fetch, symbol="industry_mapping")
                    normalized = normalize_industry_frame(raw, provider="akshare")
                    if not normalized.empty:
                        frames.append(normalized)
                except Exception:
                    continue
            if not frames:
                return pd.DataFrame(columns=INDUSTRY_COLUMNS)
            combined = pd.concat(frames, ignore_index=True)
            return combined.drop_duplicates(subset=["symbol"], keep="last").reset_index(drop=True)
        except Exception as exc:  # noqa: BLE001 - industry data must not block research workflows.
            warnings.warn(f"行业分类数据获取失败: {exc}", RuntimeWarning, stacklevel=2)
            return pd.DataFrame(columns=INDUSTRY_COLUMNS)


def normalize_industry_frame(
    raw: pd.DataFrame,
    *,
    provider: str = "akshare",
    fetched_at: datetime | None = None,
) -> pd.DataFrame:
    if raw is None or raw.empty:
        return pd.DataFrame(columns=INDUSTRY_COLUMNS)
    frame = raw.copy()
    rename_map = {
        "代码": "symbol",
        "股票代码": "symbol",
        "成分股代码": "symbol",
        "证券代码": "symbol",
        "symbol": "symbol",
        "行业代码": "industry_code",
        "板块代码": "industry_code",
        "industry_code": "industry_code",
        "行业": "industry_name",
        "行业名称": "industry_name",
        "所属行业": "industry_name",
        "板块名称": "industry_name",
        "申万一级行业": "industry_name",
        "industry_name": "industry_name",
        "日期": "effective_date",
        "更新时间": "effective_date",
        "effective_date": "effective_date",
    }
    frame = frame.rename(columns=rename_map)
    frame.columns = [str(column).strip() for column in frame.columns]
    if "symbol" not in frame.columns:
        return pd.DataFrame(columns=INDUSTRY_COLUMNS)
    if "industry_name" not in frame.columns:
        frame["industry_name"] = UNCATEGORIZED_INDUSTRY
    if "industry_code" not in frame.columns:
        frame["industry_code"] = ""
    now = fetched_at or datetime.now()
    if "effective_date" not in frame.columns:
        frame["effective_date"] = pd.Timestamp(now).normalize()
    frame["symbol"] = frame["symbol"].astype(str).map(normalize_symbol)
    frame["industry_code"] = frame["industry_code"].fillna("").astype(str)
    frame["industry_name"] = frame["industry_name"].fillna(UNCATEGORIZED_INDUSTRY).astype(str)
    frame["effective_date"] = pd.to_datetime(frame["effective_date"], errors="coerce").fillna(pd.Timestamp(now).normalize())
    frame["provider"] = str(provider)
    frame["fetched_at"] = pd.Timestamp(now)
    frame = frame.dropna(subset=["symbol"])
    frame = frame[frame["symbol"].astype(str).str.len() > 0]
    frame.loc[frame["industry_name"].str.strip() == "", "industry_name"] = UNCATEGORIZED_INDUSTRY
    return frame[INDUSTRY_COLUMNS].sort_values(["symbol", "effective_date"]).reset_index(drop=True)


def _mapping_from_frame(frame: pd.DataFrame) -> dict[str, str]:
    if frame is None or frame.empty:
        return {}
    normalized = normalize_industry_frame(frame)
    if normalized.empty:
        return {}
    latest = normalized.sort_values(["symbol", "effective_date", "fetched_at"]).drop_duplicates("symbol", keep="last")
    return {
        str(row.symbol): str(row.industry_name or UNCATEGORIZED_INDUSTRY)
        for row in latest.itertuples(index=False)
    }
