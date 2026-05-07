from __future__ import annotations

import pandas as pd

from src.analysis.scenario import ScenarioAnalyzer


def _returns(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2024-01-01", periods=len(values), freq="D"))


def test_scenario_classifies_bull_and_bear() -> None:
    analyzer = ScenarioAnalyzer(window=2, trend_threshold=0.01, high_vol_threshold=10.0)
    returns = _returns([0.02, 0.02, -0.03, -0.03])

    labels = analyzer.classify_market(returns)

    assert "bull" in set(labels)
    assert "bear" in set(labels)


def test_scenario_classifies_high_volatility() -> None:
    analyzer = ScenarioAnalyzer(window=2, trend_threshold=1.0, high_vol_threshold=0.1)
    returns = _returns([0.05, -0.05, 0.05, -0.05])

    labels = analyzer.classify_market(returns)

    assert "high_volatility" in set(labels)


def test_scenario_analyze_returns_metrics_and_best_worst() -> None:
    analyzer = ScenarioAnalyzer(window=2, trend_threshold=0.01, high_vol_threshold=10.0)
    strategy = _returns([0.01, 0.02, -0.01, -0.02, 0.01])
    benchmark = _returns([0.02, 0.02, -0.03, -0.03, 0.0])

    result = analyzer.analyze(strategy, benchmark)

    assert result.scenario_metrics.empty is False
    assert result.best_scenario is not None
    assert result.worst_scenario is not None
    assert {"scenario", "total_return", "sharpe", "max_drawdown"}.issubset(result.scenario_metrics.columns)


def test_scenario_analyze_handles_empty_overlap() -> None:
    analyzer = ScenarioAnalyzer(window=2)
    strategy = pd.Series([0.01], index=[pd.Timestamp("2024-01-01")])
    benchmark = pd.Series([0.01], index=[pd.Timestamp("2024-02-01")])

    result = analyzer.analyze(strategy, benchmark)

    assert result.scenario_metrics.empty
    assert result.best_scenario is None


def test_scenario_to_dict_contains_summary() -> None:
    analyzer = ScenarioAnalyzer(window=2, trend_threshold=0.01, high_vol_threshold=10.0)
    result = analyzer.analyze(_returns([0.01, 0.02, 0.01]), _returns([0.02, 0.02, 0.01]))

    payload = result.to_dict()

    assert "scenario_metrics" in payload
    assert "best_scenario" in payload
