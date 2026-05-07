from __future__ import annotations

import pandas as pd

from src.strategies import BuyAndHoldStrategy, MonthlyMomentumRotationStrategy
from tests.conftest import make_mock_ohlcv


def test_monthly_momentum_generates_target_weights_on_mock_data() -> None:
    market_data = {
        "510300": make_mock_ohlcv(symbol_offset=0.0),
        "518880": make_mock_ohlcv(symbol_offset=20.0),
        "511010": make_mock_ohlcv(symbol_offset=60.0),
    }
    strategy = MonthlyMomentumRotationStrategy()
    decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-04-01"),
        symbols=list(market_data),
        params={"lookback": 20, "top_n": 2},
        state={},
    )

    assert decision is not None
    assert sum(decision.target_weights.values()) == 1.0
    assert len([weight for weight in decision.target_weights.values() if weight > 0]) == 2
    assert all(signal.symbol in market_data for signal in decision.signals)


def test_buy_and_hold_generates_equal_weights_once() -> None:
    market_data = {
        "510300": make_mock_ohlcv(),
        "518880": make_mock_ohlcv(),
    }
    strategy = BuyAndHoldStrategy()
    state: dict[str, object] = {}
    first_decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-01-02"),
        symbols=list(market_data),
        params={},
        state=state,
    )
    second_decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-01-03"),
        symbols=list(market_data),
        params={},
        state=state,
    )

    assert first_decision is not None
    assert first_decision.target_weights == {"510300": 0.5, "518880": 0.5}
    assert second_decision is None

