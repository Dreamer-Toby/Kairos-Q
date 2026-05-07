from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

from src.data import CSVDataProvider
from src.engines import BacktestConfig, get_backtest_engine
from src.market import MarketRule
from src.strategies import StrategyBase, StrategyDecision, StrategySpec
from src.strategies.base import Signal


class ScheduledTargetStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="scheduled_target",
        name="ScheduledTargetStrategy",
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
        date_key = pd.Timestamp(current_date).strftime("%Y-%m-%d")
        if date_key not in schedule or date_key in state:
            return None
        state[date_key] = True
        weights = {symbol: float(schedule[date_key].get(symbol, 0.0)) for symbol in symbols}
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights=weights,
            signals=[
                Signal(symbol=symbol, score=None, selected=weights[symbol] > 0, target_weight=weights[symbol])
                for symbol in symbols
            ],
            reason="scheduled test rebalance",
        )


def _write_symbol_csv(data_dir: Path, symbol: str, rows: list[dict[str, object]]) -> None:
    pd.DataFrame(rows).to_csv(data_dir / f"{symbol}.csv", index=False, encoding="utf-8-sig")


def _base_rows(*, day2_open: float = 100.0, day2_volume: float = 100_000, extra: dict[str, object] | None = None) -> list[dict[str, object]]:
    second = {
        "date": "2024-01-03",
        "open": day2_open,
        "high": max(day2_open, 100.0),
        "low": min(day2_open, 100.0),
        "close": day2_open,
        "volume": day2_volume,
        "amount": day2_open * day2_volume,
    }
    if extra:
        second.update(extra)
    return [
        {"date": "2024-01-02", "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 100_000, "amount": 10_000_000},
        second,
        {"date": "2024-01-04", "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 100_000, "amount": 10_000_000},
    ]


def _run_constraint_case(
    tmp_path: Path,
    *,
    rows: list[dict[str, object]],
    rule: MarketRule,
    initial_cash: float = 100_000.0,
    commission: float = 0.0,
    schedule: dict[str, dict[str, float]] | None = None,
):
    _write_symbol_csv(tmp_path, "AAA", rows)
    market_data = CSVDataProvider(tmp_path).get_history(["AAA"], date(2024, 1, 1), date(2024, 1, 31))
    strategy = ScheduledTargetStrategy()
    return get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(
            symbols=["AAA"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 31),
            initial_cash=initial_cash,
            commission=commission,
            strategy_params={"schedule": schedule or {"2024-01-02": {"AAA": 1.0}}},
            market_rule=rule,
        ),
    )


def _last_rejected_order(result):
    return result.orders[result.orders["status"] == "rejected"].iloc[-1]


def _completed_orders(result):
    return result.orders[result.orders["status"] == "Completed"]


def test_suspended_symbol_order_is_rejected(tmp_path: Path) -> None:
    result = _run_constraint_case(
        tmp_path,
        rows=_base_rows(extra={"is_suspended": True}),
        rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False),
    )

    rejected = _last_rejected_order(result)
    assert rejected["reject_reason"] == "suspended_or_not_tradable"
    assert _completed_orders(result).empty


def test_limit_up_buy_is_rejected(tmp_path: Path) -> None:
    result = _run_constraint_case(
        tmp_path,
        rows=_base_rows(day2_open=110.0, extra={"limit_up": 110.0, "limit_down": 90.0}),
        rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False),
    )

    rejected = _last_rejected_order(result)
    assert rejected["reject_reason"] == "limit_up_buy_blocked"
    assert _completed_orders(result).empty


def test_limit_down_sell_is_rejected_and_position_remains(tmp_path: Path) -> None:
    rows = [
        {"date": "2024-01-02", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        {"date": "2024-01-03", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        {"date": "2024-01-04", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        {"date": "2024-01-05", "open": 90, "high": 90, "low": 90, "close": 90, "volume": 100_000, "amount": 9_000_000, "limit_down": 90, "limit_up": 110},
    ]
    result = _run_constraint_case(
        tmp_path,
        rows=rows,
        rule=MarketRule(enable_market_constraints=True, enable_volume_limit=False),
        schedule={"2024-01-02": {"AAA": 1.0}, "2024-01-04": {"AAA": 0.0}},
    )

    rejected = _last_rejected_order(result)
    assert rejected["reject_reason"] == "limit_down_sell_blocked"
    assert float(result.positions.set_index("symbol").loc["AAA", "size"]) > 0


def test_fixed_bps_slippage_changes_recorded_execution_prices(tmp_path: Path) -> None:
    buy_result = _run_constraint_case(
        tmp_path,
        rows=_base_rows(),
        rule=MarketRule(enable_market_constraints=True, enable_slippage=True, slippage_bps=10, enable_volume_limit=False),
    )
    buy = _completed_orders(buy_result).iloc[-1]
    assert buy["price"] > 100.0
    assert buy["slippage_bps"] == 10

    sell_dir = tmp_path / "sell"
    sell_dir.mkdir()
    sell_result = _run_constraint_case(
        sell_dir,
        rows=[
            {"date": "2024-01-02", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
            {"date": "2024-01-03", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
            {"date": "2024-01-04", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
            {"date": "2024-01-05", "open": 100, "high": 100, "low": 100, "close": 100, "volume": 100_000, "amount": 10_000_000},
        ],
        rule=MarketRule(enable_market_constraints=True, enable_slippage=True, slippage_bps=10, enable_volume_limit=False),
        schedule={"2024-01-02": {"AAA": 1.0}, "2024-01-04": {"AAA": 0.0}},
    )
    sell = _completed_orders(sell_result)[_completed_orders(sell_result)["is_buy"] == False].iloc[-1]
    assert sell["price"] < 100.0
    assert sell["slippage_bps"] == 10


def test_volume_limit_allows_partial_fill_rounded_to_lot(tmp_path: Path) -> None:
    result = _run_constraint_case(
        tmp_path,
        rows=_base_rows(day2_volume=5_000),
        rule=MarketRule(
            enable_market_constraints=True,
            enable_volume_limit=True,
            max_volume_participation=0.1,
            allow_partial_fill=True,
            lot_size=100,
        ),
    )

    completed = _completed_orders(result).iloc[-1]
    assert completed["constraint_status"] == "partially_filled"
    assert abs(completed["size"]) <= 500
    assert abs(completed["size"]) % 100 == 0


def test_volume_limit_rejects_when_partial_fill_disabled(tmp_path: Path) -> None:
    result = _run_constraint_case(
        tmp_path,
        rows=_base_rows(day2_volume=5_000),
        rule=MarketRule(
            enable_market_constraints=True,
            enable_volume_limit=True,
            max_volume_participation=0.1,
            allow_partial_fill=False,
            lot_size=100,
        ),
    )

    rejected = _last_rejected_order(result)
    assert rejected["reject_reason"] == "volume_limit_exceeded"


def test_lot_size_rejects_small_orders(tmp_path: Path) -> None:
    result = _run_constraint_case(
        tmp_path,
        rows=[
            {"date": "2024-01-02", "open": 2000, "high": 2000, "low": 2000, "close": 2000, "volume": 100_000, "amount": 200_000_000},
            {"date": "2024-01-03", "open": 2000, "high": 2000, "low": 2000, "close": 2000, "volume": 100_000, "amount": 200_000_000},
            {"date": "2024-01-04", "open": 2000, "high": 2000, "low": 2000, "close": 2000, "volume": 100_000, "amount": 200_000_000},
        ],
        rule=MarketRule(enable_market_constraints=True, enable_limit_check=False, enable_volume_limit=False, lot_size=100),
        initial_cash=100_000.0,
    )

    rejected = _last_rejected_order(result)
    assert rejected["reject_reason"] == "below_lot_size"


def test_insufficient_cash_shrinks_or_rejects_without_negative_cash(tmp_path: Path) -> None:
    result = _run_constraint_case(
        tmp_path,
        rows=_base_rows(day2_open=100.0),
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

    assert float(result.equity_curve["cash"].min()) >= -1e-6
    completed = _completed_orders(result)
    if not completed.empty:
        assert abs(completed.iloc[-1]["size"]) <= 900
    else:
        assert _last_rejected_order(result)["reject_reason"] == "insufficient_cash"
