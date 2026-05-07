from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Sequence

import pandas as pd
import pytest

from src.analysis import build_rebalance_audit
from src.engines import BacktestConfig, get_backtest_engine
from src.strategies import StrategyBase, StrategyDecision, StrategySpec
from src.strategies.base import Signal


class TwoStepStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="two_step_snapshot",
        name="TwoStepSnapshotStrategy",
        description="Test strategy for audit snapshots.",
        default_params={},
        param_schema={},
        required_data_fields=["open", "high", "low", "close", "volume"],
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
        schedule = {
            "2024-01-02": {"AAA": 1.0, "BBB": 0.0},
            "2024-01-05": {"AAA": 0.0, "BBB": 1.0},
        }
        key = pd.Timestamp(current_date).strftime("%Y-%m-%d")
        if key not in schedule or key in state:
            return None
        state[key] = True
        weights = schedule[key]
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights=weights,
            signals=[
                Signal(symbol=symbol, score=None, selected=weights[symbol] > 0, target_weight=weights[symbol])
                for symbol in symbols
            ],
            reason="two step snapshot",
        )


def _frame(price: float) -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-02", periods=8)
    close = pd.Series(price, index=dates, dtype=float)
    return pd.DataFrame(
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 100_000,
            "amount": close * 100_000,
        },
        index=dates,
    )


def test_audit_uses_post_rebalance_snapshot_not_final_position() -> None:
    result = get_backtest_engine("backtrader").run(
        market_data={"AAA": _frame(100.0), "BBB": _frame(100.0)},
        strategy=TwoStepStrategy(),
        config=BacktestConfig(
            symbols=["AAA", "BBB"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={},
        ),
    )

    audit = build_rebalance_audit(result).set_index("signal_date")
    first = audit.loc["2024-01-02"]
    second = audit.loc["2024-01-05"]
    final_weights = result.positions.set_index("symbol")["weight"].to_dict()

    assert first["post_rebalance_snapshot_date"] == "2024-01-03"
    assert first["final_weights_at_snapshot"]["AAA"] == pytest.approx(1.0, abs=0.05)
    assert first["final_weights_at_snapshot"]["BBB"] == pytest.approx(0.0, abs=0.05)
    assert first["final_weights_at_snapshot"] != pytest.approx(final_weights)
    assert first["target_weight_gap"]["AAA"]["weight_gap"] == pytest.approx(
        first["constrained_target_weights"]["AAA"] - first["final_weights_at_snapshot"]["AAA"]
    )

    assert second["post_rebalance_snapshot_date"] >= "2024-01-06"
    assert second["final_weights_at_snapshot"]["BBB"] == pytest.approx(1.0, abs=0.05)
