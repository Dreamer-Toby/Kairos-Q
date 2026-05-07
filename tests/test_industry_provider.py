from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
import sys

import pandas as pd

from src.data.industry import IndustryDataStore, IndustryProvider, normalize_industry_frame


def _industry_raw() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "代码": ["600000", "000001"],
            "行业代码": ["801780", "801780"],
            "行业名称": ["银行", "银行"],
        }
    )


def test_normalize_industry_frame_maps_chinese_columns() -> None:
    frame = normalize_industry_frame(_industry_raw(), fetched_at=datetime(2024, 1, 1))

    assert frame["symbol"].tolist() == ["000001", "600000"]
    assert frame["industry_name"].tolist() == ["银行", "银行"]
    assert set(["industry_code", "effective_date", "fetched_at"]).issubset(frame.columns)


def test_industry_store_saves_and_loads_rows(tmp_path) -> None:
    store = IndustryDataStore(tmp_path / "market.duckdb")
    store.save(_industry_raw(), fetched_at=datetime(2024, 1, 1))

    loaded = store.load(["600000"], effective_date="2024-12-31")

    assert len(loaded) == 1
    assert loaded.iloc[0]["industry_name"] == "银行"


def test_industry_provider_fetches_and_caches(monkeypatch, tmp_path) -> None:
    calls = {"count": 0}

    def stock_board_industry_cons_ths(**_kwargs):
        calls["count"] += 1
        return _industry_raw()

    monkeypatch.setitem(
        sys.modules,
        "akshare",
        SimpleNamespace(stock_board_industry_cons_ths=stock_board_industry_cons_ths),
    )
    provider = IndustryProvider(db_path=tmp_path / "market.duckdb", base_delay=0)

    first = provider.get_industry_mapping(use_cache=True)
    second = provider.get_industry_mapping(use_cache=True)

    assert calls["count"] == 1
    assert first["600000"] == "银行"
    assert second == first


def test_industry_provider_uses_cache_after_fetch_failure(monkeypatch, tmp_path) -> None:
    provider = IndustryProvider(db_path=tmp_path / "market.duckdb", base_delay=0)
    provider.store.save(_industry_raw(), fetched_at=datetime.now() - timedelta(days=1))

    def stock_board_industry_cons_ths(**_kwargs):
        raise RuntimeError("down")

    monkeypatch.setitem(
        sys.modules,
        "akshare",
        SimpleNamespace(stock_board_industry_cons_ths=stock_board_industry_cons_ths),
    )

    assert provider.get_industry_for_symbol("600000") == "银行"


def test_industry_provider_returns_uncategorized_for_missing_symbol(monkeypatch, tmp_path) -> None:
    def stock_board_industry_cons_ths(**_kwargs):
        raise RuntimeError("down")

    monkeypatch.setitem(
        sys.modules,
        "akshare",
        SimpleNamespace(stock_board_industry_cons_ths=stock_board_industry_cons_ths),
    )
    provider = IndustryProvider(db_path=tmp_path / "market.duckdb", base_delay=0, max_retries=0)

    assert provider.get_industry_for_symbol("600519", use_cache=False) == "未分类"
