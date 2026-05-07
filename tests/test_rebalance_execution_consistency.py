from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

from src.data import CSVDataProvider
from src.engines import BacktestConfig, get_backtest_engine
from src.market import CashPolicy, MarketRule
from src.strategies import StrategyBase, StrategyDecision, StrategySpec
from src.strategies.base import Signal


class ScheduledTargetsStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="scheduled_targets",
        name="ScheduledTargetsStrategy",
        description="Test-only scheduled target weights.",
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
            reason="scheduled rebalance",
        )


def _write_csv(path: Path, symbol: str, rows: list[dict[str, object]]) -> None:
    pd.DataFrame(rows).to_csv(path / f"{symbol}.csv", index=False, encoding="utf-8-sig")


def _base_rows(symbol: str, *, sell_blocked: bool = False, low_volume_sell: bool = False, low_volume_buy: bool = False) -> list[dict[str, object]]:
    rows = [
        {"date": "2024-01-02", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        {"date": "2024-01-03", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        {"date": "2024-01-04", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        {"date": "2024-01-05", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        {"date": "2024-01-08", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
    ]
    if symbol == "AAA" and sell_blocked:
        rows[3].update({"open": 90, "high": 90, "low": 90, "close": 90, "limit_down": 90, "limit_up": 110})
    if symbol == "AAA" and low_volume_sell:
        rows[3]["volume"] = 5_000
    if symbol == "BBB" and low_volume_buy:
        rows[4]["volume"] = 5_000
    return rows


def _run_case(
    tmp_path: Path,
    *,
    rule: MarketRule,
    cash_policy: CashPolicy | None = None,
    initial_cash: float = 100_000.0,
    commission: float = 0.0,
    aaa_rows: list[dict[str, object]] | None = None,
    bbb_rows: list[dict[str, object]] | None = None,
):
    _write_csv(tmp_path, "AAA", aaa_rows or _base_rows("AAA"))
    _write_csv(tmp_path, "BBB", bbb_rows or _base_rows("BBB"))
    market_data = CSVDataProvider(tmp_path).get_history(["AAA", "BBB"], date(2024, 1, 1), date(2024, 1, 31))
    strategy = ScheduledTargetsStrategy()
    return get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(
            symbols=["AAA", "BBB"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            initial_cash=initial_cash,
            commission=commission,
            strategy_params={
                "schedule": {
                    "2024-01-02": {"AAA": 1.0, "BBB": 0.0},
                    "2024-01-04": {"AAA": 0.0, "BBB": 1.0},
                }
            },
            market_rule=rule,
            cash_policy=cash_policy or CashPolicy(cash_buffer_pct=0.0),
        ),
    )


def _completed(result, symbol: str | None = None):
    rows = result.orders[result.orders["status"] == "Completed"]
    if symbol:
        rows = rows[rows["symbol"] == symbol]
    return rows


def test_sell_phase_is_recorded_before_buy_phase(tmp_path: Path) -> None:
    result = _run_case(tmp_path, rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False))

    stages = result.rebalance_plans[result.rebalance_plans["signal_date"] == "2024-01-04"]["execution_stage"].tolist()
    assert stages[:2] == ["sell_phase", "buy_phase"]
    orders = result.orders[result.orders["signal_date"] == "2024-01-04"]
    assert "sell_phase" in set(orders["execution_stage"])
    assert "buy_phase" in set(orders["execution_stage"])


def test_failed_sell_does_not_release_cash_for_new_buy(tmp_path: Path) -> None:
    result = _run_case(
        tmp_path,
        rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False),
        aaa_rows=_base_rows("AAA", sell_blocked=True),
    )

    sell_reject = result.orders[(result.orders["symbol"] == "AAA") & (result.orders["status"] == "rejected")].iloc[-1]
    assert sell_reject["reject_reason"] == "limit_down_sell_blocked"
    bbb_buy = _completed(result, "BBB")
    assert bbb_buy.empty
    assert float(result.equity_curve["cash"].min()) >= -1e-6
    assert float(result.positions.set_index("symbol").loc["AAA", "size"]) > 0


def test_partial_sell_only_releases_actual_cash_and_buy_is_smaller(tmp_path: Path) -> None:
    result = _run_case(
        tmp_path,
        rule=MarketRule(
            enable_market_constraints=True,
            enable_volume_limit=True,
            max_volume_participation=0.1,
            allow_partial_fill=True,
            lot_size=100,
        ),
        aaa_rows=_base_rows("AAA", low_volume_sell=True),
    )

    aaa_sell = _completed(result, "AAA")[_completed(result, "AAA")["is_buy"] == False].iloc[-1]
    bbb_buy = _completed(result, "BBB").iloc[-1]
    assert aaa_sell["constraint_status"] == "partially_filled"
    assert abs(aaa_sell["size"]) == 500
    assert bbb_buy["size"] <= 500
    assert float(result.equity_curve["cash"].min()) >= -1e-6


def test_partial_buy_updates_position_and_cash_consistently(tmp_path: Path) -> None:
    result = _run_case(
        tmp_path,
        rule=MarketRule(
            enable_market_constraints=True,
            enable_volume_limit=True,
            max_volume_participation=0.1,
            allow_partial_fill=True,
            lot_size=100,
        ),
        bbb_rows=_base_rows("BBB", low_volume_buy=True),
    )

    bbb_buy = _completed(result, "BBB").iloc[-1]
    assert bbb_buy["constraint_status"] == "partially_filled"
    assert float(result.positions.set_index("symbol").loc["BBB", "size"]) == abs(float(bbb_buy["size"]))
    assert float(result.equity_curve["cash"].min()) >= -1e-6


def test_cash_buffer_limits_buy_cash(tmp_path: Path) -> None:
    result = _run_case(
        tmp_path,
        rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False),
        cash_policy=CashPolicy(cash_buffer_pct=0.10),
    )

    buy_plan = result.rebalance_plans[result.rebalance_plans["execution_stage"] == "buy_phase"].iloc[-1]
    assert buy_plan["cash_buffer"] > 0
    bbb_buy = _completed(result, "BBB").iloc[-1]
    assert bbb_buy["expected_value"] <= buy_plan["available_cash_for_buys"] + 1e-6


def test_fee_and_slippage_shrink_buy_without_negative_cash(tmp_path: Path) -> None:
    result = _run_case(
        tmp_path,
        rule=MarketRule(
            enable_market_constraints=True,
            enable_slippage=True,
            slippage_bps=100,
            enable_volume_limit=False,
            lot_size=100,
        ),
        commission=0.01,
    )

    bbb_buy = _completed(result, "BBB").iloc[-1]
    assert bbb_buy["slippage_bps"] == 100
    assert bbb_buy["size"] < 1000
    assert float(result.equity_curve["cash"].min()) >= -1e-6


def test_lot_size_still_applies_after_cash_scaling(tmp_path: Path) -> None:
    bbb_rows = _base_rows("BBB")
    for row in bbb_rows:
        row["open"] = row["high"] = row["low"] = row["close"] = 2000
        row["amount"] = 2000 * row["volume"]
    result = _run_case(
        tmp_path,
        rule=MarketRule(enable_market_constraints=True, enable_limit_check=False, enable_volume_limit=False, lot_size=100),
        bbb_rows=bbb_rows,
    )

    rejected = result.orders[(result.orders["symbol"] == "BBB") & (result.orders["status"] == "rejected")].iloc[-1]
    assert rejected["reject_reason"] in {"below_lot_size", "insufficient_cash_after_buffer", "insufficient_cash"}

