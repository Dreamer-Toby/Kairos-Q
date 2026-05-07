from __future__ import annotations

from datetime import date
from types import SimpleNamespace
import sys

import pandas as pd

from src.data.fundamental import AKShareFundamentalProvider, FundamentalDataStore, normalize_fundamental_frame


def _fundamental_raw() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "日期": ["2024-01-01", "2024-02-01"],
            "市盈率(TTM)": [10.0, 12.0],
            "市净率": [1.1, 1.2],
            "总市值": [1000.0, 1200.0],
            "流通市值": [800.0, 900.0],
        }
    )


def test_normalize_fundamental_frame_maps_chinese_columns() -> None:
    frame = normalize_fundamental_frame(_fundamental_raw(), symbol="600000")

    assert frame["symbol"].tolist() == ["600000", "600000"]
    assert frame["pe_ttm"].tolist() == [10.0, 12.0]
    assert "available_at" in frame.columns


def test_fundamental_store_saves_and_loads_rows(tmp_path) -> None:
    store = FundamentalDataStore(tmp_path / "market.duckdb")
    store.save(normalize_fundamental_frame(_fundamental_raw(), symbol="600000"))

    loaded = store.load(["600000"], start_date="2024-01-01", end_date="2024-12-31")

    assert len(loaded) == 2
    assert float(loaded.iloc[-1]["pb"]) == 1.2


def test_fundamental_store_uses_point_in_time_available_at(tmp_path) -> None:
    store = FundamentalDataStore(tmp_path / "market.duckdb")
    frame = normalize_fundamental_frame(_fundamental_raw(), symbol="600000")
    frame.loc[1, "available_at"] = pd.Timestamp("2024-03-01")
    store.save(frame)

    latest = store.latest_as_of(["600000"], "2024-02-15")

    assert len(latest) == 1
    assert float(latest.iloc[0]["pe_ttm"]) == 10.0


def test_akshare_fundamental_provider_fetches_and_caches(monkeypatch, tmp_path) -> None:
    calls = {"count": 0}

    def stock_a_lg_indicator(**_kwargs):
        calls["count"] += 1
        return _fundamental_raw()

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_a_lg_indicator=stock_a_lg_indicator))
    provider = AKShareFundamentalProvider(db_path=tmp_path / "market.duckdb", base_delay=0)

    first = provider.get_fundamentals(["600000"], date(2024, 1, 1), date(2024, 12, 31), use_cache=True)
    second = provider.get_fundamentals(["600000"], date(2024, 1, 1), date(2024, 12, 31), use_cache=True)

    assert calls["count"] == 1
    assert len(first) == 2
    assert len(second) == 2


def test_fundamental_provider_returns_empty_on_fetch_failure(monkeypatch, tmp_path) -> None:
    def stock_a_lg_indicator(**_kwargs):
        raise RuntimeError("down")

    monkeypatch.setitem(sys.modules, "akshare", SimpleNamespace(stock_a_lg_indicator=stock_a_lg_indicator))
    provider = AKShareFundamentalProvider(db_path=tmp_path / "market.duckdb", base_delay=0, max_retries=0)

    frame = provider.get_fundamentals(["600000"], use_cache=False)

    assert frame.empty
