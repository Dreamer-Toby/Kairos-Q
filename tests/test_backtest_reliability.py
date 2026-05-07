from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src.analysis import analyze_performance
from src.data import CSVDataProvider
from src.engines import BacktestConfig, get_backtest_engine
from src.strategies import BuyAndHoldStrategy, MonthlyMomentumRotationStrategy


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "csv"
SYMBOLS = ["AAA", "BBB", "CCC"]


def _load_fixture_market_data() -> dict[str, pd.DataFrame]:
    return CSVDataProvider(FIXTURE_DIR).get_history(
        SYMBOLS,
        date(2024, 1, 1),
        date(2024, 3, 31),
    )


def _run_monthly_momentum(top_n: int = 1):
    strategy = MonthlyMomentumRotationStrategy()
    return get_backtest_engine("backtrader").run(
        market_data=_load_fixture_market_data(),
        strategy=strategy,
        config=BacktestConfig(
            symbols=SYMBOLS,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 3, 31),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={"lookback": 3, "top_n": top_n},
        ),
    )


def test_monthly_rebalance_signals_only_on_first_tradable_day_per_month() -> None:
    result = _run_monthly_momentum(top_n=1)
    signal_dates = sorted(result.rebalances["signal_date"].unique().tolist())

    assert signal_dates == ["2024-01-05", "2024-02-01", "2024-03-01"]
    assert "2024-01-02" not in signal_dates
    assert result.rebalances.groupby("signal_date").size().to_dict() == {
        "2024-01-05": 3,
        "2024-02-01": 3,
        "2024-03-01": 3,
    }


def test_momentum_ranking_and_selected_symbols_match_golden_expectations() -> None:
    result = _run_monthly_momentum(top_n=1)
    rows = result.rebalances.set_index(["signal_date", "symbol"])

    expected_scores = {
        ("2024-01-05", "AAA"): 0.0,
        ("2024-01-05", "BBB"): 0.0,
        ("2024-01-05", "CCC"): 0.0,
        ("2024-02-01", "AAA"): 110 / 100 - 1,
        ("2024-02-01", "BBB"): 130 / 100 - 1,
        ("2024-02-01", "CCC"): 103 / 100 - 1,
        ("2024-03-01", "AAA"): 105 / 110 - 1,
        ("2024-03-01", "BBB"): 130 / 130 - 1,
        ("2024-03-01", "CCC"): 160 / 103 - 1,
    }
    for key, expected in expected_scores.items():
        assert rows.loc[key, "score"] == pytest.approx(expected)

    selected_by_date = (
        result.rebalances[result.rebalances["selected"]]
        .groupby("signal_date")["symbol"]
        .apply(list)
        .to_dict()
    )
    assert selected_by_date == {
        "2024-01-05": ["AAA"],
        "2024-02-01": ["BBB"],
        "2024-03-01": ["CCC"],
    }


def test_target_weights_for_top_one_and_top_two_are_exact() -> None:
    top_one = _run_monthly_momentum(top_n=1).rebalances
    march_one = top_one[top_one["signal_date"] == "2024-03-01"].set_index("symbol")
    assert march_one.loc["CCC", "target_weight"] == 1.0
    assert march_one.loc["AAA", "target_weight"] == 0.0
    assert march_one.loc["BBB", "target_weight"] == 0.0

    top_two = _run_monthly_momentum(top_n=2).rebalances
    march_two = top_two[top_two["signal_date"] == "2024-03-01"].set_index("symbol")
    assert march_two.loc["CCC", "target_weight"] == 0.5
    assert march_two.loc["BBB", "target_weight"] == 0.5
    assert march_two.loc["AAA", "target_weight"] == 0.0


def test_order_records_capture_signal_order_and_execution_dates() -> None:
    result = _run_monthly_momentum(top_n=1)
    completed = result.orders[result.orders["status"] == "Completed"].copy()

    expected_columns = {
        "symbol",
        "signal_date",
        "order_date",
        "executed_date",
        "order_type",
        "size",
        "price",
        "value",
        "commission",
        "status",
    }
    assert expected_columns.issubset(set(result.orders.columns))
    assert not completed.empty
    assert set(completed["order_type"]) == {"market"}

    first_buy = completed[(completed["signal_date"] == "2024-01-05") & (completed["symbol"] == "AAA")].iloc[0]
    assert first_buy["order_date"] == "2024-01-05"
    assert first_buy["executed_date"] == "2024-01-08"
    assert first_buy["size"] > 0
    assert first_buy["price"] == pytest.approx(100.0)

    feb_orders = completed[completed["signal_date"] == "2024-02-01"].set_index("symbol")
    assert feb_orders.loc["AAA", "size"] < 0
    assert feb_orders.loc["BBB", "size"] > 0
    assert feb_orders.loc["AAA", "executed_date"] == "2024-02-02"
    assert feb_orders.loc["BBB", "executed_date"] == "2024-02-02"


def test_equity_curve_and_drawdown_are_consistent() -> None:
    result = _run_monthly_momentum(top_n=1)
    equity = result.equity_curve

    assert not equity.empty
    dates = pd.to_datetime(equity["date"])
    assert dates.is_monotonic_increasing
    assert not equity["value"].isna().any()
    assert equity["returns"].iloc[0] == 0.0
    expected_drawdown = equity["value"] / equity["value"].cummax() - 1
    assert equity["drawdown"].tolist() == pytest.approx(expected_drawdown.tolist())
    assert (equity["drawdown"] <= 1e-12).all()
    assert result.final_value == pytest.approx(float(equity["value"].iloc[-1]))

    report = analyze_performance(equity, initial_cash=result.initial_cash)
    assert report.drawdown.max() <= 1e-12


def test_commission_reduces_or_preserves_final_value_direction() -> None:
    market_data = _load_fixture_market_data()
    strategy = BuyAndHoldStrategy()
    engine = get_backtest_engine("backtrader")
    base_config = dict(
        symbols=SYMBOLS,
        start_date=date(2024, 1, 1),
        end_date=date(2024, 3, 31),
        initial_cash=100_000.0,
        strategy_params=strategy.spec.default_params,
    )

    no_fee = engine.run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(commission=0.0, **base_config),
    )
    with_fee = engine.run(
        market_data=market_data,
        strategy=BuyAndHoldStrategy(),
        config=BacktestConfig(commission=0.001, **base_config),
    )

    assert no_fee.final_value > 0
    assert with_fee.final_value <= no_fee.final_value


def test_final_positions_have_reasonable_date_and_weights() -> None:
    result = _run_monthly_momentum(top_n=1)
    positions = result.positions

    assert set(["date", "symbol", "size", "market_value", "weight"]).issubset(positions.columns)
    assert set(positions["symbol"]) == set(SYMBOLS)
    assert (positions["date"] == "2024-03-29").all()
    assert positions["weight"].sum() == pytest.approx(1.0, abs=0.05)
