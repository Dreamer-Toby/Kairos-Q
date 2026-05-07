from __future__ import annotations

import pandas as pd

from src.analysis import analyze_performance


def test_analyze_performance_handles_simple_equity_curve() -> None:
    equity_curve = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=5, freq="D"),
            "value": [100.0, 101.0, 99.0, 103.0, 105.0],
        }
    )

    report = analyze_performance(equity_curve, initial_cash=100.0)

    assert report.metrics["final_value"] == 105.0
    assert round(report.metrics["total_return"], 4) == 0.05
    assert report.metrics["max_drawdown"] < 0
    assert not report.monthly_returns.empty


def test_analyze_performance_calculates_sortino_ratio() -> None:
    equity = pd.Series(
        [100.0, 110.0, 105.0, 120.0, 115.0],
        index=pd.date_range("2024-01-01", periods=5, freq="D"),
    )

    report = analyze_performance(equity, initial_cash=100.0)

    assert report.metrics["sortino"] is not None
    assert report.metrics["sortino"] > 0


def test_analyze_performance_calculates_omega_ratio() -> None:
    equity = pd.Series(
        [100.0, 110.0, 100.0, 120.0],
        index=pd.date_range("2024-01-01", periods=4, freq="D"),
    )

    report = analyze_performance(equity, initial_cash=100.0)

    returns = equity.pct_change().dropna()
    expected = returns[returns > 0].sum() / abs(returns[returns < 0].sum())
    assert round(report.metrics["omega"], 6) == round(float(expected), 6)


def test_analyze_performance_calculates_max_drawdown_duration_days() -> None:
    equity = pd.Series(
        [100.0, 120.0, 90.0, 110.0, 121.0],
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-05", "2024-01-07", "2024-01-10"]),
    )

    report = analyze_performance(equity, initial_cash=100.0)

    assert report.metrics["max_drawdown_duration_days"] == 8


def test_analyze_performance_calculates_monthly_win_rate() -> None:
    equity = pd.Series(
        [100.0, 110.0, 99.0, 120.0],
        index=pd.to_datetime(["2024-01-01", "2024-01-31", "2024-02-29", "2024-03-31"]),
    )

    report = analyze_performance(equity, initial_cash=100.0)

    assert round(report.metrics["monthly_win_rate"], 4) == 0.6667


def test_analyze_performance_calculates_longest_losing_months() -> None:
    equity = pd.Series(
        [100.0, 110.0, 100.0, 90.0, 120.0],
        index=pd.to_datetime(["2024-01-01", "2024-01-31", "2024-02-29", "2024-03-31", "2024-04-30"]),
    )

    report = analyze_performance(equity, initial_cash=100.0)

    assert report.metrics["longest_losing_months"] == 2


def test_analyze_performance_includes_final_equity_alias() -> None:
    equity = pd.Series([100.0, 108.0], index=pd.date_range("2024-01-01", periods=2, freq="D"))

    report = analyze_performance(equity, initial_cash=100.0)

    assert report.metrics["final_equity"] == 108.0
