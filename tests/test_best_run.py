from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.analysis import build_run_index, compare_current_to_best
from src.analysis.best_run import calculate_run_score
from tests.run_fake_helpers import write_fake_run


def test_best_run_finds_best_by_total_return_and_rank(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_a", total_return=0.10)
    write_fake_run(tmp_path, "20240102_120000_b", total_return=0.20)
    write_fake_run(tmp_path, "20240103_120000_c", total_return=0.05)
    run_index = build_run_index(tmp_path).index

    result = compare_current_to_best(run_index, "20240101_120000_a", metric="total_return")
    row = result.summary.iloc[0]

    assert row["best_run_id"] == "20240102_120000_b"
    assert row["current_rank"] == 2
    assert row["total_candidates"] == 3
    assert bool(row["is_current_best"]) is False


def test_best_run_finds_best_by_sharpe_and_current_best(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_a", sharpe=1.0)
    write_fake_run(tmp_path, "20240102_120000_b", sharpe=2.0)
    run_index = build_run_index(tmp_path).index

    result = compare_current_to_best(run_index, "20240102_120000_b", metric="sharpe")
    row = result.summary.iloc[0]

    assert row["best_run_id"] == "20240102_120000_b"
    assert row["current_rank"] == 1
    assert bool(row["is_current_best"]) is True


def test_best_run_excludes_archived_runs(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_active", total_return=0.1)
    write_fake_run(
        tmp_path,
        "20240102_120000_archived",
        total_return=0.5,
        metadata={"archived": True},
    )
    run_index = build_run_index(tmp_path).index

    result = compare_current_to_best(run_index, "20240101_120000_active", metric="total_return", exclude_archived=True)

    assert result.summary.iloc[0]["best_run_id"] == "20240101_120000_active"
    assert result.summary.iloc[0]["total_candidates"] == 1


def test_run_score_handles_complete_and_missing_metrics() -> None:
    score = calculate_run_score({"annual_return": 0.2, "max_drawdown": -0.05, "sharpe": 1.0})
    missing = calculate_run_score({"annual_return": 0.2, "max_drawdown": None, "sharpe": 1.0})

    assert score == 0.65
    assert missing is None
