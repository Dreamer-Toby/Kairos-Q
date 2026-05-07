from __future__ import annotations

import numpy as np
import pandas as pd

from src.strategies import (
    EqualWeightRebalanceStrategy,
    MovingAverageTrendStrategy,
    VolatilityAdjustedMomentumStrategy,
    default_registry,
)


def _ohlcv_from_close(close: list[float]) -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=len(close))
    series = pd.Series(close, index=dates, dtype=float)
    return pd.DataFrame(
        {
            "open": series,
            "high": series + 1.0,
            "low": series - 1.0,
            "close": series,
            "volume": 1_000,
            "amount": 10_000,
        },
        index=dates,
    )


def test_additional_strategies_are_registered_with_metadata() -> None:
    registry = default_registry()

    for strategy_id in ["equal_weight_rebalance", "moving_average_trend", "volatility_adjusted_momentum"]:
        spec = registry.get(strategy_id).spec
        assert strategy_id in set(registry.ids())
        assert spec.description
        assert spec.param_schema


def test_equal_weight_rebalance_outputs_equal_weights() -> None:
    strategy = EqualWeightRebalanceStrategy()
    market_data = {
        "AAA": _ohlcv_from_close(list(np.linspace(100, 120, 40))),
        "BBB": _ohlcv_from_close(list(np.linspace(100, 130, 40))),
        "CCC": _ohlcv_from_close(list(np.linspace(100, 90, 40))),
    }

    decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-02-01"),
        symbols=["AAA", "BBB", "CCC"],
        params={"rebalance_frequency": "monthly"},
        state={},
    )

    assert decision is not None
    assert decision.target_weights == {"AAA": 1 / 3, "BBB": 1 / 3, "CCC": 1 / 3}
    assert sum(decision.target_weights.values()) == 1.0


def test_moving_average_trend_holds_only_symbols_with_positive_trend() -> None:
    strategy = MovingAverageTrendStrategy()
    market_data = {
        "UP": _ohlcv_from_close(list(np.linspace(100, 150, 80))),
        "DOWN": _ohlcv_from_close(list(np.linspace(150, 100, 80))),
    }

    decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-04-01"),
        symbols=["UP", "DOWN"],
        params={"short_window": 5, "long_window": 20},
        state={},
    )

    assert decision is not None
    assert decision.target_weights["UP"] == 1.0
    assert decision.target_weights["DOWN"] == 0.0
    assert sum(decision.target_weights.values()) <= 1.0


def test_moving_average_trend_can_return_empty_allocation() -> None:
    strategy = MovingAverageTrendStrategy()
    market_data = {
        "AAA": _ohlcv_from_close(list(np.linspace(150, 100, 80))),
        "BBB": _ohlcv_from_close(list(np.linspace(130, 90, 80))),
    }

    decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-04-01"),
        symbols=["AAA", "BBB"],
        params={"short_window": 5, "long_window": 20},
        state={},
    )

    assert decision is not None
    assert decision.target_weights == {"AAA": 0.0, "BBB": 0.0}


def test_volatility_adjusted_momentum_selects_expected_top_symbols() -> None:
    strategy = VolatilityAdjustedMomentumStrategy()
    market_data = {
        "AAA": _ohlcv_from_close(list(np.linspace(100, 140, 90))),
        "BBB": _ohlcv_from_close(list(np.linspace(100, 125, 90))),
        "CCC": _ohlcv_from_close(list(np.linspace(100, 90, 90))),
    }

    decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-05-01"),
        symbols=["AAA", "BBB", "CCC"],
        params={
            "lookback": 20,
            "volatility_window": 20,
            "top_n": 2,
            "weighting_method": "equal_weight",
        },
        state={},
    )

    assert decision is not None
    selected = {signal.symbol for signal in decision.signals if signal.selected}
    assert selected == {"AAA", "BBB"}
    assert decision.target_weights["AAA"] == 0.5
    assert decision.target_weights["BBB"] == 0.5
    assert sum(decision.target_weights.values()) <= 1.0
