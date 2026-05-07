from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd
import pytest

from src.analysis import build_rebalance_audit
from src.data import CSVDataProvider
from src.engines import BacktestConfig, get_backtest_engine
from src.market import CashPolicy, MarketRule
from src.risk import PortfolioConstraintConfig
from src.strategies import BuyAndHoldStrategy, StrategyBase, StrategyDecision, StrategySpec
from src.strategies.base import Signal
from tests.conftest import make_mock_ohlcv


class ScheduledAuditStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="scheduled_audit",
        name="ScheduledAuditStrategy",
        description="Test-only scheduled strategy for audit cases.",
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
        schedule: dict[str, dict[str, float]] = params["schedule"]
        key = pd.Timestamp(current_date).strftime("%Y-%m-%d")
        if key not in schedule or key in state:
            return None
        state[key] = True
        weights = {symbol: float(schedule[key].get(symbol, 0.0)) for symbol in symbols}
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights=weights,
            signals=[
                Signal(symbol=symbol, score=None, selected=weights[symbol] > 0, target_weight=weights[symbol])
                for symbol in symbols
            ],
            reason="audit scheduled rebalance",
        )


class OverweightAuditStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="overweight_audit",
        name="OverweightAuditStrategy",
        description="Test-only overweight strategy.",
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
            reason="audit overweight rebalance",
        )


def _write_csv(data_dir: Path, symbol: str, rows: list[dict[str, object]]) -> None:
    pd.DataFrame(rows).to_csv(data_dir / f"{symbol}.csv", index=False, encoding="utf-8-sig")


def _rows(
    *,
    day2_open: float = 100.0,
    day2_volume: float = 100_000,
    day2_extra: dict[str, object] | None = None,
) -> list[dict[str, object]]:
    day2 = {
        "date": "2024-01-03",
        "open": day2_open,
        "high": max(day2_open, 100.0),
        "low": min(day2_open, 100.0),
        "close": day2_open,
        "volume": day2_volume,
        "amount": day2_open * day2_volume,
    }
    if day2_extra:
        day2.update(day2_extra)
    return [
        {"date": "2024-01-02", "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 100_000, "amount": 10_000_000},
        day2,
        {"date": "2024-01-04", "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 100_000, "amount": 10_000_000},
    ]


def _run_single_symbol_case(
    tmp_path: Path,
    *,
    rows: list[dict[str, object]],
    rule: MarketRule,
    initial_cash: float = 100_000.0,
    commission: float = 0.0,
):
    _write_csv(tmp_path, "AAA", rows)
    market_data = CSVDataProvider(tmp_path).get_history(["AAA"], date(2024, 1, 1), date(2024, 1, 31))
    return get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=ScheduledAuditStrategy(),
        config=BacktestConfig(
            symbols=["AAA"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            initial_cash=initial_cash,
            commission=commission,
            strategy_params={"schedule": {"2024-01-02": {"AAA": 1.0}}},
            market_rule=rule,
            cash_policy=CashPolicy(cash_buffer_pct=0.0),
        ),
    )


def test_normal_rebalance_audit_contains_core_fields() -> None:
    result = get_backtest_engine("backtrader").run(
        market_data={"AAA": make_mock_ohlcv(periods=8), "BBB": make_mock_ohlcv(symbol_offset=5, periods=8)},
        strategy=BuyAndHoldStrategy(),
        config=BacktestConfig(
            symbols=["AAA", "BBB"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={},
        ),
    )

    audit = build_rebalance_audit(result)

    assert not audit.empty
    row = audit.iloc[0]
    assert row["signal_date"]
    assert isinstance(row["raw_target_weights"], dict)
    assert isinstance(row["constrained_target_weights"], dict)
    assert row["human_readable_summary"]


def test_risk_constraint_audit_explains_weight_cap() -> None:
    result = get_backtest_engine("backtrader").run(
        market_data={"AAA": make_mock_ohlcv(periods=8)},
        strategy=OverweightAuditStrategy(),
        config=BacktestConfig(
            symbols=["AAA"],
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

    row = build_rebalance_audit(result).iloc[0]

    assert row["raw_target_weights"]["AAA"] == pytest.approx(1.0)
    assert row["constrained_target_weights"]["AAA"] == pytest.approx(0.5)
    assert "max_position_weight" in row["risk_rules_applied"]
    assert "风险约束" in row["human_readable_summary"]


def test_rejected_market_constraint_audit_explains_reason(tmp_path: Path) -> None:
    result = _run_single_symbol_case(
        tmp_path,
        rows=_rows(day2_open=110.0, day2_extra={"limit_up": 110.0, "limit_down": 90.0}),
        rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False),
    )

    row = build_rebalance_audit(result).iloc[0]

    assert row["rejected_orders"]
    assert "limit_up_buy_blocked" in row["rejected_reasons"]
    assert row["main_reason_for_gap"] == "limit_up_buy_blocked"
    assert "未成交" in row["human_readable_summary"]


def test_partial_fill_audit_marks_partial_and_weight_gap(tmp_path: Path) -> None:
    result = _run_single_symbol_case(
        tmp_path,
        rows=_rows(day2_volume=5_000),
        rule=MarketRule(
            enable_market_constraints=True,
            enable_volume_limit=True,
            max_volume_participation=0.1,
            allow_partial_fill=True,
            lot_size=100,
        ),
    )

    row = build_rebalance_audit(result).iloc[0]

    assert row["partially_filled_orders"]
    assert "partial fill" in row["constraint_summary"]
    assert row["target_weight_gap"]
    assert "部分成交" in row["human_readable_summary"]


def test_cash_shortfall_audit_detects_insufficient_cash(tmp_path: Path) -> None:
    result = _run_single_symbol_case(
        tmp_path,
        rows=_rows(day2_open=100.0),
        rule=MarketRule(
            enable_market_constraints=True,
            enable_slippage=True,
            slippage_bps=500,
            enable_volume_limit=False,
            lot_size=100,
        ),
        initial_cash=100_000.0,
        commission=0.01,
    )

    row = build_rebalance_audit(result).iloc[0]

    assert row["cash_shortfall_flag"] or "现金不足" in row["human_readable_summary"]
    assert row["main_reason_for_gap"] in {"insufficient_cash", "lot_size_or_cash_residual"}


def test_audit_can_export_csv_and_handles_empty_result() -> None:
    empty_result = type(
        "EmptyResult",
        (),
        {
            "rebalances": pd.DataFrame(),
            "rebalance_plans": pd.DataFrame(),
            "orders": pd.DataFrame(),
            "cash_records": pd.DataFrame(),
            "equity_curve": pd.DataFrame(),
            "positions": pd.DataFrame(),
            "strategy_id": "empty",
        },
    )()

    audit = build_rebalance_audit(empty_result)

    assert audit.empty
    assert isinstance(audit.to_csv(index=False), str)
