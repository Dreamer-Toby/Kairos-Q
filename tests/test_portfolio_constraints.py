from __future__ import annotations

from datetime import date
from typing import Any, Mapping, Sequence

import pandas as pd
import pytest

from src.engines import BacktestConfig, get_backtest_engine
from src.market import CashPolicy, MarketRule
from src.risk import PortfolioConstraintConfig, PortfolioConstraintEngine, RiskContext
from src.strategies import StrategyBase, StrategyDecision, StrategySpec
from src.strategies.base import Signal
from tests.conftest import make_mock_ohlcv


class OverweightStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="overweight_test",
        name="OverweightTestStrategy",
        description="Test-only strategy that outputs an overweight target.",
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
        if state.get("done"):
            return None
        state["done"] = True
        weights = {symbol: 0.0 for symbol in symbols}
        weights[symbols[0]] = 1.0
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights=weights,
            signals=[
                Signal(symbol=symbol, score=None, selected=weights[symbol] > 0, target_weight=weights[symbol])
                for symbol in symbols
            ],
            reason="overweight test",
        )


def _context(
    current_weights: dict[str, float] | None = None,
    *,
    current_drawdown: float = 0.0,
) -> RiskContext:
    return RiskContext(
        current_weights=current_weights or {},
        cash_weight=1.0,
        portfolio_value=100_000.0,
        current_drawdown=current_drawdown,
    )


def test_max_position_weight_caps_single_symbol() -> None:
    result = PortfolioConstraintEngine(
        PortfolioConstraintConfig(enabled=True, max_position_weight=0.5, min_cash_weight=0.0)
    ).apply(
        date=pd.Timestamp("2024-01-02"),
        raw_target_weights={"AAA": 1.0},
        context=_context(),
    )

    assert result.constrained_target_weights["AAA"] == pytest.approx(0.5)
    assert "max_position_weight" in result.rules_applied


def test_min_cash_weight_scales_total_exposure() -> None:
    result = PortfolioConstraintEngine(
        PortfolioConstraintConfig(enabled=True, max_position_weight=1.0, min_cash_weight=0.1)
    ).apply(
        date=pd.Timestamp("2024-01-02"),
        raw_target_weights={"AAA": 0.5, "BBB": 0.5},
        context=_context(),
    )

    assert result.constrained_target_weights["AAA"] == pytest.approx(0.45)
    assert result.constrained_target_weights["BBB"] == pytest.approx(0.45)
    assert sum(result.constrained_target_weights.values()) <= 0.9 + 1e-12


def test_buy_blacklist_prevents_position_increase() -> None:
    result = PortfolioConstraintEngine(
        PortfolioConstraintConfig(enabled=True, min_cash_weight=0.0, buy_blacklist=["AAA"])
    ).apply(
        date=pd.Timestamp("2024-01-02"),
        raw_target_weights={"AAA": 0.5},
        context=_context({"AAA": 0.0}),
    )

    assert result.constrained_target_weights["AAA"] == 0.0
    assert "buy_blacklist" in result.rules_applied


def test_sell_blacklist_prevents_position_decrease() -> None:
    result = PortfolioConstraintEngine(
        PortfolioConstraintConfig(enabled=True, min_cash_weight=0.0, sell_blacklist=["AAA"])
    ).apply(
        date=pd.Timestamp("2024-01-02"),
        raw_target_weights={"AAA": 0.0},
        context=_context({"AAA": 0.5}),
    )

    assert result.constrained_target_weights["AAA"] >= 0.5
    assert "sell_blacklist" in result.rules_applied


def test_max_turnover_per_rebalance_scales_weight_changes() -> None:
    result = PortfolioConstraintEngine(
        PortfolioConstraintConfig(
            enabled=True,
            max_position_weight=1.0,
            min_cash_weight=0.0,
            max_turnover_per_rebalance=0.5,
        )
    ).apply(
        date=pd.Timestamp("2024-01-02"),
        raw_target_weights={"AAA": 0.0, "BBB": 1.0},
        context=_context({"AAA": 1.0, "BBB": 0.0}),
    )

    weights = result.constrained_target_weights
    turnover = (abs(weights["AAA"] - 1.0) + abs(weights["BBB"] - 0.0)) / 2.0
    assert weights["AAA"] == pytest.approx(0.5)
    assert weights["BBB"] == pytest.approx(0.5)
    assert turnover <= 0.5 + 1e-12
    assert "max_turnover_per_rebalance" in result.rules_applied


def test_drawdown_control_scales_total_risk_weight_when_enabled() -> None:
    result = PortfolioConstraintEngine(
        PortfolioConstraintConfig(
            enabled=True,
            max_position_weight=1.0,
            min_cash_weight=0.0,
            enable_drawdown_control=True,
            max_drawdown_limit=0.15,
            drawdown_risk_target_weight=0.5,
        )
    ).apply(
        date=pd.Timestamp("2024-01-02"),
        raw_target_weights={"AAA": 0.5, "BBB": 0.5},
        context=_context(current_drawdown=-0.2),
    )

    assert sum(result.constrained_target_weights.values()) <= 0.5 + 1e-12
    assert "drawdown_control" in result.rules_applied


def test_engine_records_raw_and_constrained_weights_and_executes_constrained_target() -> None:
    symbols = ["AAA"]
    result = get_backtest_engine("backtrader").run(
        market_data={symbol: make_mock_ohlcv(periods=8) for symbol in symbols},
        strategy=OverweightStrategy(),
        config=BacktestConfig(
            symbols=symbols,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={},
            market_rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False),
            cash_policy=CashPolicy(cash_buffer_pct=0.0),
            portfolio_constraints=PortfolioConstraintConfig(
                enabled=True,
                max_position_weight=0.5,
                min_cash_weight=0.0,
            ),
        ),
    )

    rebalance = result.rebalances.iloc[0]
    assert rebalance["raw_target_weights"]["AAA"] == pytest.approx(1.0)
    assert rebalance["constrained_target_weights"]["AAA"] == pytest.approx(0.5)
    assert rebalance["target_weight"] == pytest.approx(0.5)
    assert rebalance["risk_rules_applied"] == ["max_position_weight"]

    plan = result.rebalance_plans.iloc[0]
    assert plan["raw_target_weights"]["AAA"] == pytest.approx(1.0)
    assert plan["constrained_target_weights"]["AAA"] == pytest.approx(0.5)
    assert plan["planned_buys"][0]["target_weight"] == pytest.approx(0.5)

    completed = result.orders[result.orders["status"] == "Completed"]
    assert not completed.empty
    assert completed.iloc[-1]["target_weight"] == pytest.approx(0.5)
