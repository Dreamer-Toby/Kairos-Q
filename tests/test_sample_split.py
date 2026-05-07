from __future__ import annotations

from datetime import date

import pytest

from src.analysis.sample_split import (
    compare_train_test_performance,
    train_test_split_by_cutoff,
    train_test_split_by_date,
)


def test_train_test_split_by_date_returns_expected_ranges() -> None:
    split = train_test_split_by_date("2024-01-01", "2024-01-10", train_ratio=0.6)

    assert split.train_start == date(2024, 1, 1)
    assert split.train_end == date(2024, 1, 6)
    assert split.test_start == date(2024, 1, 7)
    assert split.test_end == date(2024, 1, 10)


def test_train_test_split_by_cutoff_returns_expected_ranges() -> None:
    split = train_test_split_by_cutoff("2024-01-01", "2024-01-10", "2024-01-04")

    assert split.train_end == date(2024, 1, 4)
    assert split.test_start == date(2024, 1, 5)
    assert split.test_end == date(2024, 1, 10)


def test_train_test_split_by_date_rejects_invalid_ratio() -> None:
    with pytest.raises(ValueError):
        train_test_split_by_date("2024-01-01", "2024-01-10", train_ratio=1.0)


def test_train_test_split_by_cutoff_rejects_boundary_cutoff() -> None:
    with pytest.raises(ValueError):
        train_test_split_by_cutoff("2024-01-01", "2024-01-10", "2024-01-10")


def test_compare_train_test_performance_flags_large_decay() -> None:
    report = compare_train_test_performance(
        {"run_score": 1.0, "sharpe": 2.0},
        {"run_score": 0.2, "sharpe": 0.5},
        decay_threshold=0.5,
    )

    assert "run_score_sample_decay:0.20" in report.warnings
    assert report.differences["run_score"] == -0.8
