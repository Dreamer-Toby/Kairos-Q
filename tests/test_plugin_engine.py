from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Sequence

import pandas as pd

from src.engines import BacktestConfig, get_backtest_engine
from src.strategies import StrategyBase, StrategyDecision, StrategyRegistry, StrategySpec
from src.strategies.base import Signal
from tests.conftest import make_mock_ohlcv


class TestEqualWeightStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="test_equal_weight",
        name="TestEqualWeightStrategy",
        description="Test-only equal weight strategy.",
        default_params={},
        param_schema={},
        required_data_fields=["open", "high", "low", "close", "volume", "amount"],
        supported_frequencies=["daily"],
        asset_types=["etf"],
    )

    def generate_target_weights(
        self,
        market_data: Mapping[str, pd.DataFrame],
        current_date: pd.Timestamp,
        symbols: Sequence[str],
        params: Mapping[str, Any],
        state: dict[str, Any],
    ) -> StrategyDecision | None:
        if state.get("done"):
            return None
        weight = 1.0 / len(symbols)
        state["done"] = True
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights={symbol: weight for symbol in symbols},
            signals=[
                Signal(symbol=symbol, score=None, selected=True, target_weight=weight)
                for symbol in symbols
            ],
            reason="test plugin rebalance",
        )


def test_custom_strategy_runs_through_registry_and_engine_without_app_changes() -> None:
    registry = StrategyRegistry()
    registry.register(TestEqualWeightStrategy)
    strategy = registry.create("test_equal_weight")
    symbols = ["510300", "518880"]
    market_data = {symbol: make_mock_ohlcv(periods=30) for symbol in symbols}

    result = get_backtest_engine().run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(
            symbols=symbols,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 2, 29),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={},
        ),
    )

    assert result.strategy_id == "test_equal_weight"
    assert not result.equity_curve.empty
    assert not result.rebalances.empty

