from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.experiments import BatchRunPayload, run_batch
from src.experiments.batch_runner import expand_parameter_grid


class DummyResult:
    strategy_id = "dummy"
    equity_curve = pd.DataFrame({"date": ["2024-01-01"], "value": [100.0]})
    position_history = pd.DataFrame({"date": ["2024-01-01"], "symbol": ["AAA"], "size": [1]})
    orders = pd.DataFrame({"symbol": ["AAA"], "status": ["completed"]})
    rebalances = pd.DataFrame({"signal_date": ["2024-01-01"]})
    rebalance_plans = pd.DataFrame()


def test_expand_parameter_grid_builds_cartesian_product() -> None:
    grid = expand_parameter_grid({"lookback": [20, 60], "top_n": [1, 2]})

    assert grid == [
        {"lookback": 20, "top_n": 1},
        {"lookback": 20, "top_n": 2},
        {"lookback": 60, "top_n": 1},
        {"lookback": 60, "top_n": 2},
    ]


def test_batch_runner_exports_successful_runs_and_records_metadata(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    batches_dir = tmp_path / "batches"

    def runner(config: dict) -> BatchRunPayload:
        lookback = config["strategy_params"]["lookback"]
        return BatchRunPayload(
            strategy_id="dummy",
            config=config,
            result=DummyResult(),
            performance_summary={
                "total_return": lookback / 1000,
                "annual_return": lookback / 500,
                "max_drawdown": -0.05,
                "sharpe": 1.0,
            },
        )

    result = run_batch(
        base_config={"strategy_id": "dummy", "strategy_params": {"top_n": 1}},
        parameter_grid={"lookback": [20, 60]},
        run_callable=runner,
        runs_dir=runs_dir,
        batches_dir=batches_dir,
        batch_id="batch_test",
    )

    assert len(result.summary) == 2
    assert set(result.summary["status"]) == {"ok"}
    assert (batches_dir / "batch_test" / "batch_summary.csv").exists()
    run_dirs = list(runs_dir.iterdir())
    assert len(run_dirs) == 2
    metadata_text = (run_dirs[0] / "metadata.json").read_text(encoding="utf-8")
    assert "batch_test" in metadata_text
    assert "lookback" in metadata_text


def test_batch_runner_continues_after_failed_run(tmp_path: Path) -> None:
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
        parameter_grid={"lookback": [20, 60, 120]},
        run_callable=runner,
        runs_dir=runs_dir,
        batches_dir=batches_dir,
        batch_id="batch_fail",
    )

    assert result.summary["status"].tolist() == ["ok", "error", "ok"]
    assert result.summary.loc[1, "error"] == "boom"
    assert len(list(runs_dir.iterdir())) == 2
