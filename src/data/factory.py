from __future__ import annotations

from src.data.akshare_provider import AKShareETFProvider
from src.data.base import DataProvider
from src.data.csv_provider import CSVDataProvider


def get_data_provider(provider_id: str = "akshare_etf") -> DataProvider:
    """Return a market data provider by id."""
    normalized_id = provider_id.strip().lower()
    if normalized_id in {"akshare", "akshare_etf"}:
        return AKShareETFProvider()
    if normalized_id == "csv":
        return CSVDataProvider()
    raise ValueError(f"未知数据源: {provider_id}")
