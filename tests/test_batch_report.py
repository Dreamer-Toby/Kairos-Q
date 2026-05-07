from __future__ import annotations

from pathlib import Path

import json
import pandas as pd

from src.analysis.batch_report import build_batch_report, export_batch_report_markdown
from tests.run_fake_helpers import write_fake_run


def _write_batch(base_dir: Path, batch_id: str, *, with_metadata: bool = True) -> Path:
    batch_dir = base_dir / batch_id
    batch_dir.mkdir(parents=True)
    pd.DataFrame(
        {
            "batch_id": [batch_id, batch_id],
            "run_id": ["20240101_120000_a", "20240102_120000_b"],
            "status": ["ok", "error"],
            "parameter_set": [
                json.dumps({"strategy_params.lookback": 20, "strategy_params.top_n": 1}),
                json.dumps({"strategy_params.lookback": 60, "strategy_params.top_n": 2}),
            ],
            "error": ["", "boom"],
            "total_return": [0.1, None],
            "max_drawdown": [-0.05, None],
            "sharpe": [1.0, None],
            "annual_return": [0.2, None],
            "run_score": [0.65, None],
        }
    ).to_csv(batch_dir / "batch_summary.csv", index=False)
    if with_metadata:
        (batch_dir / "batch_metadata.json").write_text(
            json.dumps(
                {
                    "batch_id": batch_id,
                    "title": "Batch Title",
                    "notes": "notes",
                    "tags": ["research"],
                    "status": "completed_with_errors",
                    "total_runs": 2,
                    "succeeded_runs": 1,
                    "failed_runs": 1,
                    "created_at": "2024-01-01 12:00:00",
                    "completed_at": "2024-01-01 12:10:00",
                    "parameter_grid": {
                        "strategy_params.lookback": [20, 60],
                        "strategy_params.top_n": [1, 2],
                    },
                    "best_run_id": "20240101_120000_a",
                    "best_metric": "run_score",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    return batch_dir


def test_batch_report_builds_and_exports_markdown(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    runs_dir = tmp_path / "runs"
    _write_batch(batches_dir, "batch_a")
    write_fake_run(runs_dir, "20240101_120000_a", total_return=0.1, annual_return=0.2, sharpe=1.0)
    write_fake_run(runs_dir, "20240102_120000_b", total_return=0.2, annual_return=0.3, sharpe=1.5)

    report = build_batch_report("batch_a", batches_dir=batches_dir, runs_dir=runs_dir)

    assert report.batch_id == "batch_a"
    assert "最高 run_score" in " ".join(report.key_findings)
    assert report.result_summary["best_run_by_run_score"]["run_id"] == "20240101_120000_a"
    assert "strategy_params.lookback" in report.parameter_grid_summary["parameter_grid"]
    assert report.statistical_credibility["available"] is True
    markdown = export_batch_report_markdown(report)
    assert "Batch Report: Batch Title" in markdown
    assert "failed_runs" in markdown
    assert "统计可信度" in markdown
    assert "多重检验结果" in markdown


def test_batch_report_tolerates_missing_metadata(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    runs_dir = tmp_path / "runs"
    _write_batch(batches_dir, "batch_missing", with_metadata=False)

    report = build_batch_report("batch_missing", batches_dir=batches_dir, runs_dir=runs_dir)

    assert any("missing_batch_metadata.json" in warning for warning in report.warnings)
    assert report.metadata["batch_id"] == "batch_missing"
