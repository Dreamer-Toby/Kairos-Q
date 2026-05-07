from __future__ import annotations

from pathlib import Path

import json
import pandas as pd

from src.analysis.experiment_comparison import compare_experiment, load_batch_summary
from tests.run_fake_helpers import write_fake_run


def _write_batch(base_dir: Path, batch_id: str) -> Path:
    batch_dir = base_dir / batch_id
    batch_dir.mkdir(parents=True)
    pd.DataFrame(
        {
            "batch_id": [batch_id, batch_id],
            "run_id": ["20240101_120000_a", "20240102_120000_b"],
            "status": ["ok", "ok"],
            "parameter_set": [
                json.dumps({"lookback": 20, "top_n": 1}),
                json.dumps({"lookback": 60, "top_n": 1}),
            ],
            "error": ["", ""],
            "total_return": [0.1, 0.2],
            "max_drawdown": [-0.05, -0.08],
            "sharpe": [1.0, 1.5],
            "sortino": [1.2, 1.8],
            "annual_return": [0.2, 0.3],
            "run_score": [0.65, 0.97],
        }
    ).to_csv(batch_dir / "batch_summary.csv", index=False)
    return batch_dir


def test_experiment_comparison_loads_and_sorts_batch(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    runs_dir = tmp_path / "runs"
    _write_batch(batches_dir, "batch_a")
    write_fake_run(runs_dir, "20240101_120000_a", total_return=0.1, annual_return=0.2, sharpe=1.0)
    write_fake_run(runs_dir, "20240102_120000_b", total_return=0.2, annual_return=0.3, sharpe=1.5)

    result = compare_experiment("batch_a", batches_dir=batches_dir, runs_dir=runs_dir, sort_by="run_score")

    assert result.experiment_summary["run_id"].tolist()[0] == "20240102_120000_b"
    assert "strategy_id" in result.experiment_summary.columns


def test_experiment_comparison_builds_parameter_effect_summary(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    runs_dir = tmp_path / "runs"
    _write_batch(batches_dir, "batch_a")

    result = compare_experiment(
        "batch_a",
        batches_dir=batches_dir,
        runs_dir=runs_dir,
        parameter_name="lookback",
    )

    assert result.parameter_effect_summary["lookback"].tolist() == [20, 60]
    assert "total_return" in result.parameter_effect_summary.columns
    assert "sortino" in result.parameter_effect_summary.columns


def test_experiment_comparison_can_sort_by_sortino(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    runs_dir = tmp_path / "runs"
    _write_batch(batches_dir, "batch_a")

    result = compare_experiment("batch_a", batches_dir=batches_dir, runs_dir=runs_dir, sort_by="sortino")

    assert result.experiment_summary["run_id"].tolist()[0] == "20240102_120000_b"


def test_experiment_comparison_tolerates_missing_parameter(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    runs_dir = tmp_path / "runs"
    _write_batch(batches_dir, "batch_a")

    result = compare_experiment("batch_a", batches_dir=batches_dir, runs_dir=runs_dir, parameter_name="missing")

    assert result.parameter_effect_summary.empty
    assert "parameter_not_found:missing" in result.warnings


def test_batch_summary_csv_is_safe_to_load(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    _write_batch(batches_dir, "batch_a")

    frame = load_batch_summary("batch_a", batches_dir)

    assert isinstance(frame.loc[0, "parameter_set"], dict)
    assert "run_id" in frame.to_csv(index=False)
