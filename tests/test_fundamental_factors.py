from __future__ import annotations

import numpy as np
import pandas as pd

from src.data.fundamental import FundamentalDataStore, normalize_fundamental_frame
from src.factors import MarketCapFactor, PBFactor, PEFactor, default_registry


def _prices() -> dict[str, pd.DataFrame]:
    dates = pd.date_range("2024-01-01", periods=3)
    return {
        "600000": pd.DataFrame({"close": [10, 11, 12]}, index=dates),
        "000001": pd.DataFrame({"close": [20, 21, 22]}, index=dates),
    }


def _store(tmp_path) -> FundamentalDataStore:
    store = FundamentalDataStore(tmp_path / "market.duckdb")
    raw = pd.DataFrame(
        {
            "date": ["2024-01-01", "2024-01-01"],
            "symbol": ["600000", "000001"],
            "pe_ttm": [10.0, 20.0],
            "pb": [1.0, 2.0],
            "market_cap": [1000.0, 2000.0],
            "circulating_cap": [800.0, 1600.0],
        }
    )
    store.save(normalize_fundamental_frame(raw))
    return store


def test_fundamental_factors_registered() -> None:
    registry = default_registry()

    assert {"pe_ttm", "pb", "market_cap"}.issubset(set(registry.ids()))


def test_pe_factor_reads_latest_point_in_time_value(tmp_path) -> None:
    _store(tmp_path)

    values = PEFactor(db_path=tmp_path / "market.duckdb").compute(_prices(), pd.Timestamp("2024-01-02"))

    assert values["600000"] == 10.0


def test_pb_factor_reads_latest_point_in_time_value(tmp_path) -> None:
    _store(tmp_path)

    values = PBFactor(db_path=tmp_path / "market.duckdb").compute(_prices(), pd.Timestamp("2024-01-02"))

    assert values["000001"] == 2.0


def test_market_cap_factor_reads_latest_point_in_time_value(tmp_path) -> None:
    _store(tmp_path)

    values = MarketCapFactor(db_path=tmp_path / "market.duckdb").compute(_prices(), pd.Timestamp("2024-01-02"))

    assert values["600000"] == 1000.0


def test_fundamental_factor_returns_nan_for_missing_symbol(tmp_path) -> None:
    _store(tmp_path)
    prices = {"999999": pd.DataFrame({"close": [1.0]}, index=[pd.Timestamp("2024-01-02")])}

    values = PEFactor(db_path=tmp_path / "market.duckdb").compute(prices, pd.Timestamp("2024-01-02"))

    assert np.isnan(values["999999"])
