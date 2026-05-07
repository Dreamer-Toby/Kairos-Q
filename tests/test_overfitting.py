from __future__ import annotations

import pandas as pd

from src.analysis.overfitting import OverfitDetector


def test_overfit_detector_flags_high_risk() -> None:
    result = OverfitDetector(decay_threshold=0.8, sharpe_warning_threshold=0.7).detect(
        train_metrics={"run_score": 1.0},
        test_metrics={"run_score": 0.2},
        batch_summary=pd.DataFrame({"run_score": [10.0, 1.0, 0.9], "sharpe": [0.2, 0.1, 0.1]}),
        deflated_sharpe=0.1,
    )

    assert result.risk_level == "high"
    assert result.signals["sample_decay"]["flag"] is True
    assert result.signals["parameter_gap"]["flag"] is True


def test_overfit_detector_reports_low_risk_when_signals_are_clean() -> None:
    result = OverfitDetector(decay_threshold=0.6, sharpe_warning_threshold=0.5).detect(
        train_metrics={"run_score": 1.0},
        test_metrics={"run_score": 0.9},
        batch_summary=pd.DataFrame({"run_score": [1.0, 0.9, 0.85], "sharpe": [2.0, 1.8, 1.7]}),
        deflated_sharpe=0.9,
    )

    assert result.risk_level == "low"
    assert "未发现明显过拟合信号。" in result.reasons


def test_overfit_detector_flags_large_parameter_gap() -> None:
    result = OverfitDetector().detect(
        batch_summary=pd.DataFrame({"run_score": [1.0, 0.1], "sharpe": [1.0, 0.9]}),
        deflated_sharpe=0.8,
    )

    assert result.risk_level == "medium"
    assert result.signals["parameter_gap"]["flag"] is True
