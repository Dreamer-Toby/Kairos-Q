from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.experiments import BatchRunPayload, run_batch


class DummyResult:
    strategy_id = "dummy"
    equity_curve = pd.DataFrame({"date": ["2024-01-01"], "value": [100.0]})
    position_history = pd.DataFrame({"date": ["2024-01-01"], "symbol": ["AAA"], "size": [1]})
    orders = pd.DataFrame({"symbol": ["AAA"], "status": ["completed"]})
    rebalances = pd.DataFrame({"signal_date": ["2024-01-01"]})
    rebalance_plans = pd.DataFrame()


def test_batch_launch_writes_metadata_and_continues_after_failure(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    batches_dir = tmp_path / "batches"

    def runner(config: dict) -> BatchRunPayload:
        if config["strategy_params"]["lookback"] == 60:
            raise RuntimeError("boom")
        return BatchRunPayload(
            strategy_id="dummy",
            config=config,
            result=DummyResult(),
            performance_summary={"total_return": 0.1, "annual_return": 0.2, "max_drawdown": -0.05, "sharpe": 1.0},
        )

    result = run_batch(
        base_config={"strategy_id": "dummy", "strategy_params": {}},
        parameter_grid={"strategy_params.lookback": [20, 60, 120]},
        run_callable=runner,
        runs_dir=runs_dir,
        batches_dir=batches_dir,
        batch_id="batch_launch",
        batch_title="launch test",
        batch_notes="grid launch",
        batch_tags=["research"],
    )

    metadata_path = batches_dir / "batch_launch" / "batch_metadata.json"
    assert metadata_path.exists()
    metadata = metadata_path.read_text(encoding="utf-8")
    assert "completed_with_errors" in metadata
    assert "launch test" in metadata
    assert "research" in metadata
    assert result.metadata["total_runs"] == 3
    assert result.metadata["succeeded_runs"] == 2
    assert result.metadata["failed_runs"] == 1
    assert (batches_dir / "batch_launch" / "batch_summary.csv").exists()
    assert (batches_dir / "batch_launch" / "batch_report.md").exists()
    assert len(list(runs_dir.iterdir())) == 2


def test_batch_launch_progress_metadata_contains_batch_id_and_parameter_set(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    batches_dir = tmp_path / "batches"

    def runner(config: dict) -> BatchRunPayload:
        return BatchRunPayload(
            strategy_id="dummy",
            config=config,
            result=DummyResult(),
            performance_summary={"total_return": 0.1, "annual_return": 0.2, "max_drawdown": -0.05, "sharpe": 1.0},
        )

    result = run_batch(
        base_config={"strategy_id": "dummy", "strategy_params": {}},
        parameter_grid={"strategy_params.lookback": [20]},
        run_callable=runner,
        runs_dir=runs_dir,
        batches_dir=batches_dir,
        batch_id="batch_meta",
    )

    run_dir = next(runs_dir.iterdir())
    metadata_text = (run_dir / "metadata.json").read_text(encoding="utf-8")
    assert "batch_meta" in metadata_text
    assert "strategy_params" in metadata_text
    assert result.metadata["status"] == "completed"
