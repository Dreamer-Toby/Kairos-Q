from __future__ import annotations

import pandas as pd

from src.analysis.statistical_tests import bootstrap_significance, strategy_significance_test


def test_strategy_significance_one_sample_positive_returns() -> None:
    result = strategy_significance_test(pd.Series([0.01, 0.02, 0.015, 0.018]))

    assert result.sample_size == 4
    assert result.t_statistic is not None
    assert result.p_value is not None


def test_strategy_significance_paired_test_uses_excess_returns() -> None:
    result = strategy_significance_test(pd.Series([0.02, 0.03, 0.01]), pd.Series([0.01, 0.01, 0.0]))

    assert result.test_type == "paired_t_test"
    assert result.sample_size == 3


def test_strategy_significance_handles_too_few_returns() -> None:
    result = strategy_significance_test(pd.Series([0.01]))

    assert result.p_value is None
    assert result.significant_5pct is False


def test_bootstrap_significance_is_reproducible() -> None:
    first = bootstrap_significance(pd.Series([0.01, 0.02, -0.005, 0.015]), n_bootstrap=200, seed=7)
    second = bootstrap_significance(pd.Series([0.01, 0.02, -0.005, 0.015]), n_bootstrap=200, seed=7)

    assert first["p_value"] == second["p_value"]
    assert first["bootstrap_samples"] == 200


def test_bootstrap_significance_handles_empty_returns() -> None:
    result = bootstrap_significance(pd.Series(dtype=float))

    assert result["p_value"] is None
    assert result["significant_5pct"] is False
