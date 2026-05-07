from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src.engines import BacktestConfig, get_backtest_engine
from src.strategies import BuyAndHoldStrategy
from tests.conftest import make_mock_ohlcv


def test_position_history_records_actual_broker_state_daily() -> None:
    symbols = ["AAA", "BBB"]
    result = get_backtest_engine("backtrader").run(
        market_data={symbol: make_mock_ohlcv(periods=10) for symbol in symbols},
        strategy=BuyAndHoldStrategy(),
        config=BacktestConfig(
            symbols=symbols,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={},
        ),
    )

    history = result.position_history

    assert not history.empty
    required = {"date", "symbol", "size", "market_value", "weight", "cash", "portfolio_value"}
    assert required.issubset(history.columns)
    assert pd.to_datetime(history["date"]).is_monotonic_increasing
    assert not history["cash"].isna().any()
    assert not history["portfolio_value"].isna().any()
    assert (history["portfolio_value"] > 0).all()
    assert (history["weight"].abs() <= 1.1).all()

    first_day = history[history["date"] == history["date"].min()]
    assert (first_day["size"] == 0).all()
    later = history[pd.to_datetime(history["date"]) > pd.Timestamp("2024-01-02")]
    assert later["size"].abs().sum() > 0
    sample = later.iloc[-1]
    assert sample["weight"] == pytest.approx(sample["market_value"] / sample["portfolio_value"])
