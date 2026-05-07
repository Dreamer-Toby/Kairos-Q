from __future__ import annotations

import json

import pandas as pd

from src.engines import BacktestConfig, get_backtest_engine
from src.strategies import MultiFactorStrategy, default_registry


def _market_data() -> dict[str, pd.DataFrame]:
    dates = pd.date_range("2024-01-01", periods=90, freq="D")
    data: dict[str, pd.DataFrame] = {}
    closes = {
        "AAA": [10 + index * 0.20 for index in range(90)],
        "BBB": [10 + index * 0.10 for index in range(90)],
        "CCC": [20 - index * 0.05 for index in range(90)],
    }
    for symbol, close in closes.items():
        data[symbol] = pd.DataFrame(
            {
                "open": close,
                "high": [value + 0.1 for value in close],
                "low": [value - 0.1 for value in close],
                "close": close,
                "volume": [100000.0] * len(close),
                "amount": [1000000.0] * len(close),
            },
            index=dates,
        )
    return data


def _params(**overrides: object) -> dict[str, object]:
    params: dict[str, object] = {
        "factor_ids": "momentum,mean_reversion",
        "factor_weights": json.dumps({"momentum": 1.0, "mean_reversion": 0.5}),
        "factor_params": json.dumps({"momentum": {"window": 5}, "mean_reversion": {"window": 5}}),
        "optimizer": "max_sharpe",
        "normalization_method": "rank",
        "covariance_method": "sample",
        "covariance_lookback": 20,
        "rebalance_frequency": "daily",
        "min_weight": 0.0,
        "max_weight": 1.0,
        "long_only": True,
    }
    params.update(overrides)
    return params


def test_multi_factor_strategy_is_registered() -> None:
    registry = default_registry()

    assert "multi_factor" in set(registry.ids())
    assert registry.get("multi_factor") is MultiFactorStrategy


def test_multi_factor_strategy_generates_weights_from_factor_alpha() -> None:
    strategy = MultiFactorStrategy()

    decision = strategy.generate_target_weights(
        _market_data(),
        pd.Timestamp("2024-03-30"),
        ["AAA", "BBB", "CCC"],
        _params(),
        {},
    )

    assert decision is not None
    assert round(sum(decision.target_weights.values()), 6) == 1.0
    assert decision.target_weights["AAA"] > decision.target_weights["CCC"]


def test_multi_factor_strategy_equal_weight_optimizer_outputs_equal_allocations() -> None:
    decision = MultiFactorStrategy().generate_target_weights(
        _market_data(),
        pd.Timestamp("2024-03-30"),
        ["AAA", "BBB", "CCC"],
        _params(optimizer="equal_weight"),
        {},
    )

    assert decision is not None
    assert round(decision.target_weights["AAA"], 6) == 0.333333
    assert round(decision.target_weights["BBB"], 6) == 0.333333


def test_multi_factor_strategy_honors_factor_weights() -> None:
    positive = MultiFactorStrategy().generate_target_weights(
        _market_data(),
        pd.Timestamp("2024-03-30"),
        ["AAA", "BBB", "CCC"],
        _params(factor_weights=json.dumps({"momentum": 1.0}), factor_ids="momentum"),
        {},
    )
    negative = MultiFactorStrategy().generate_target_weights(
        _market_data(),
        pd.Timestamp("2024-03-30"),
        ["AAA", "BBB", "CCC"],
        _params(factor_weights=json.dumps({"momentum": -1.0}), factor_ids="momentum"),
        {},
    )

    assert positive is not None and negative is not None
    assert positive.signals[0].score != negative.signals[0].score
    assert positive.target_weights["AAA"] > negative.target_weights["AAA"]


def test_multi_factor_strategy_monthly_rebalances_once_per_month() -> None:
    state: dict[str, object] = {}
    strategy = MultiFactorStrategy()

    first = strategy.generate_target_weights(_market_data(), pd.Timestamp("2024-03-01"), ["AAA", "BBB", "CCC"], _params(rebalance_frequency="monthly"), state)
    second = strategy.generate_target_weights(_market_data(), pd.Timestamp("2024-03-02"), ["AAA", "BBB", "CCC"], _params(rebalance_frequency="monthly"), state)

    assert first is not None
    assert second is None


def test_multi_factor_strategy_returns_none_when_data_insufficient() -> None:
    short_data = {symbol: frame.iloc[:3] for symbol, frame in _market_data().items()}

    decision = MultiFactorStrategy().generate_target_weights(
        short_data,
        pd.Timestamp("2024-01-03"),
        ["AAA", "BBB", "CCC"],
        _params(),
        {},
    )

    assert decision is None


def test_multi_factor_strategy_can_run_through_backtest_engine() -> None:
    market_data = _market_data()
    engine = get_backtest_engine("backtrader")
    config = BacktestConfig(
        symbols=["AAA", "BBB", "CCC"],
        start_date=pd.Timestamp("2024-01-01").date(),
        end_date=pd.Timestamp("2024-03-30").date(),
        initial_cash=100000.0,
        commission=0.0,
        strategy_params=_params(rebalance_frequency="monthly", optimizer="equal_weight"),
    )

    result = engine.run(market_data, MultiFactorStrategy(), config)

    assert not result.equity_curve.empty
    assert not result.rebalances.empty
    assert result.strategy_id == "multi_factor"
