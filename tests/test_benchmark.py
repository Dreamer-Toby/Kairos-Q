from __future__ import annotations

import pandas as pd

from src.analysis import BenchmarkConfig, analyze_benchmark


def _market_data() -> dict[str, pd.DataFrame]:
    dates = pd.bdate_range("2024-01-01", periods=5)
    return {
        "AAA": pd.DataFrame({"close": [100, 101, 102, 103, 104]}, index=dates),
        "BBB": pd.DataFrame({"close": [50, 50, 51, 51, 52]}, index=dates),
    }


def _strategy_equity() -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=5)
    return pd.DataFrame({"date": dates.strftime("%Y-%m-%d"), "value": [100, 101, 103, 104, 105]})


def test_buy_and_hold_symbol_benchmark_generates_aligned_curve_and_metrics() -> None:
    report = analyze_benchmark(
        strategy_equity_curve=_strategy_equity(),
        market_data=_market_data(),
        initial_cash=100.0,
        symbols=["AAA", "BBB"],
        config=BenchmarkConfig(enabled=True, benchmark_type="buy_and_hold_symbol", symbol="AAA"),
    )

    assert not report.equity_curve.empty
    assert set(["strategy_value", "benchmark_value", "excess_return"]).issubset(report.equity_curve.columns)
    assert "benchmark_total_return" in report.metrics
    assert report.metrics["strategy_excess_return"] != 0


def test_equal_weight_universe_benchmark_generates_curve() -> None:
    report = analyze_benchmark(
        strategy_equity_curve=_strategy_equity(),
        market_data=_market_data(),
        initial_cash=100.0,
        symbols=["AAA", "BBB"],
        config=BenchmarkConfig(enabled=True, benchmark_type="equal_weight_universe"),
    )

    assert not report.equity_curve.empty
    assert report.equity_curve["benchmark_value"].iloc[0] == 100.0


def test_missing_benchmark_data_returns_warning_without_crashing() -> None:
    report = analyze_benchmark(
        strategy_equity_curve=_strategy_equity(),
        market_data=_market_data(),
        initial_cash=100.0,
        symbols=["AAA"],
        config=BenchmarkConfig(enabled=True, benchmark_type="buy_and_hold_symbol", symbol="MISSING"),
    )

    assert report.equity_curve.empty
    assert report.warnings
