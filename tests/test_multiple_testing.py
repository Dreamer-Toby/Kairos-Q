from __future__ import annotations

import pandas as pd

from src.analysis.multiple_testing import (
    bonferroni_correction,
    build_multiple_testing_frame,
    deflated_sharpe_ratio,
    fdr_correction,
)


def test_bonferroni_correction_adjusts_p_values() -> None:
    result = bonferroni_correction([0.01, 0.02, 0.2], alpha=0.05)

    assert round(result.loc[0, "adjusted_p_value"], 4) == 0.03
    assert result["significant"].tolist() == [True, False, False]


def test_fdr_correction_preserves_input_order() -> None:
    result = fdr_correction([0.02, 0.01, 0.2], alpha=0.05)

    assert result["p_value"].tolist() == [0.02, 0.01, 0.2]
    assert result["significant"].tolist() == [True, True, False]


def test_deflated_sharpe_ratio_is_lower_with_more_trials() -> None:
    one_trial = deflated_sharpe_ratio(1.0, 1, observations=252)
    many_trials = deflated_sharpe_ratio(1.0, 100, observations=252)

    assert 0.0 <= many_trials <= one_trial <= 1.0


def test_build_multiple_testing_frame_adds_significance_columns() -> None:
    frame = pd.DataFrame({"run_id": ["a", "b"], "sharpe": [2.0, 0.1], "run_score": [1.0, 0.1]})

    result = build_multiple_testing_frame(frame, observations=252)

    assert "bonferroni_significant" in result.columns
    assert "fdr_significant" in result.columns
    assert bool(result.loc[0, "fdr_significant"]) is True
