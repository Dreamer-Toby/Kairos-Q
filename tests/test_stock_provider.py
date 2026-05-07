from __future__ import annotations

from datetime import date
from types import SimpleNamespace
import sys

import pandas as pd

from src.data.akshare_provider import AKShareETFProvider
from src.data.symbol_utils import AssetType, akshare_provider_id_for_symbol, detect_asset_type


def _raw() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "日期": ["2024-01-02", "2024-01-03"],
            "开盘": [10.0, 11.0],
            "最高": [11.0, 12.0],
            "最低": [9.0, 10.0],
            "收盘": [10.5, 11.5],
            "成交量": [1000, 1100],
            "成交额": [10000, 12100],
        }
    )


def test_symbol_utils_detects_etf_stock_and_index() -> None:
    assert detect_asset_type("510300") == AssetType.ETF
    assert detect_asset_type("600000") == AssetType.STOCK
    assert detect_asset_type("000300") == AssetType.INDEX


def test_provider_id_routes_by_symbol_type() -> None:
    assert akshare_provider_id_for_symbol("510300") == "akshare_etf"
    assert akshare_provider_id_for_symbol("600000") == "akshare_stock"
    assert akshare_provider_id_for_symbol("000905") == "akshare_index"


def test_akshare_provider_fetches_stock_with_stock_api(monkeypatch, tmp_path) -> None:
    calls: list[str] = []

    def stock_zh_a_hist(**_kwargs):
        calls.append("stock")
        return _raw()

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_zh_a_hist=stock_zh_a_hist))
    provider = AKShareETFProvider(cache_dir=tmp_path, base_delay=0)

    frame = provider.get_symbol_history("600000", date(2024, 1, 2), date(2024, 1, 3), use_cache=False)

    assert calls == ["stock"]
    assert frame["close"].tolist() == [10.5, 11.5]


def test_akshare_provider_fetches_index_with_index_api(monkeypatch, tmp_path) -> None:
    calls: list[str] = []

    def stock_zh_index_daily_em(**_kwargs):
        calls.append("index")
        return _raw()

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_zh_index_daily_em=stock_zh_index_daily_em))
    provider = AKShareETFProvider(cache_dir=tmp_path, base_delay=0)

    frame = provider.get_symbol_history("000300", date(2024, 1, 2), date(2024, 1, 3), use_cache=False)

    assert calls == ["index"]
    assert len(frame) == 2


def test_akshare_provider_fetches_etf_with_etf_api(monkeypatch, tmp_path) -> None:
    calls: list[str] = []

    def fund_etf_hist_em(**_kwargs):
        calls.append("etf")
        return _raw()

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(fund_etf_hist_em=fund_etf_hist_em))
    provider = AKShareETFProvider(cache_dir=tmp_path, base_delay=0)

    frame = provider.get_symbol_history("510300", date(2024, 1, 2), date(2024, 1, 3), use_cache=False)

    assert calls == ["etf"]
    assert list(frame.columns) == ["open", "high", "low", "close", "volume", "amount"]


def test_akshare_provider_uses_duckdb_cache_by_asset_type(monkeypatch, tmp_path) -> None:
    calls = {"stock": 0}

    def stock_zh_a_hist(**_kwargs):
        calls["stock"] += 1
        return _raw()

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_zh_a_hist=stock_zh_a_hist))
    provider = AKShareETFProvider(cache_dir=tmp_path, base_delay=0)

    first = provider.get_symbol_history("600000", date(2024, 1, 2), date(2024, 1, 3), use_cache=True)
    second = provider.get_symbol_history("600000", date(2024, 1, 2), date(2024, 1, 3), use_cache=True)

    assert calls["stock"] == 1
    assert first["close"].tolist() == second["close"].tolist()
