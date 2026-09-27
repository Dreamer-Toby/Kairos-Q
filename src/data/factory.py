from __future__ import annotations

from src.data.global_provider import GlobalDailyProvider
from src.data.base import DataProvider
from src.data.csv_provider import CSVDataProvider


def get_data_provider(provider_id: str = "global_daily") -> DataProvider:
    """Return a market data provider by id."""
    normalized_id = provider_id.strip().lower()
    if normalized_id in {"global_daily", "akshare", "akshare_etf"}:
        return GlobalDailyProvider()
    if normalized_id == "csv":
        return CSVDataProvider()
    raise ValueError(f"未知数据源: {provider_id}")
