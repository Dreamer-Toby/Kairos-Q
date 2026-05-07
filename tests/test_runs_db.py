from __future__ import annotations

from pathlib import Path

import json
import pandas as pd

from src.analysis.batch_report import build_batch_index
from src.analysis.db import RunsDB, get_runs_db_path
from src.analysis.run_exporter import export_backtest_run
from src.analysis.run_index import build_run_index
from src.analysis.run_metadata import update_run_metadata
from tests.run_fake_helpers import write_fake_run


class DummyResult:
    strategy_id = "dummy"
    equity_curve = pd.DataFrame({"date": ["2024-01-01"], "value": [100.0]})
    position_history = pd.DataFrame({"date": ["2024-01-01"], "symbol": ["AAA"], "size": [1]})
    orders = pd.DataFrame({"symbol": ["AAA"], "status": ["completed"]})
    trades = pd.DataFrame()
    rebalances = pd.DataFrame({"signal_date": ["2024-01-01"]})
    rebalance_plans = pd.DataFrame()


def test_runs_db_upserts_and_queries_run_record(tmp_path: Path) -> None:
    db = RunsDB(tmp_path / "runs.sqlite")

    db.upsert_run_record(
        {
            "run_id": "run_a",
            "strategy_id": "monthly_momentum",
            "total_return": 0.1,
            "parameter_set": {"lookback": 60},
            "warnings": ["missing_orders.csv"],
        }
    )

    rows = db.list_runs()
    row = rows.iloc[0]
    assert row["run_id"] == "run_a"
    assert row["strategy_id"] == "monthly_momentum"
    assert row["total_return"] == 0.1
    assert row["parameter_set"] == {"lookback": 60}
    assert row["warnings"] == ["missing_orders.csv"]


def test_runs_db_updates_metadata_without_losing_metrics(tmp_path: Path) -> None:
    db = RunsDB(tmp_path / "runs.sqlite")
    db.upsert_run_record({"run_id": "run_a", "total_return": 0.2, "sharpe": 1.5})

    db.upsert_run_record({"run_id": "run_a", "title": "favorite run", "favorite": True})

    row = db.get_run("run_a")
    assert row is not None
    assert row["total_return"] == 0.2
    assert row["sharpe"] == 1.5
    assert row["title"] == "favorite run"
    assert row["favorite"] is True


def test_runs_db_upserts_and_queries_batch_record(tmp_path: Path) -> None:
    db = RunsDB(tmp_path / "runs.sqlite")

    db.upsert_batch_record(
        {
            "batch_id": "batch_a",
            "title": "grid",
            "status": "completed",
            "total_runs": 4,
            "tags": ["research", "grid"],
            "parameter_grid": {"lookback": [20, 60]},
        }
    )

    row = db.list_batches().iloc[0]
    assert row["batch_id"] == "batch_a"
    assert row["status"] == "completed"
    assert row["total_runs"] == 4
    assert row["tags"] == "research, grid"
    assert row["parameter_grid"] == {"lookback": [20, 60]}


def test_export_backtest_run_writes_sqlite_run_row(tmp_path: Path) -> None:
    run_dir = export_backtest_run(
        base_dir=tmp_path,
        strategy_id="dummy",
        config={"strategy_id": "dummy", "data_provider_id": "csv"},
        result=DummyResult(),
        performance_summary={"total_return": 0.1, "annual_return": 0.2, "max_drawdown": -0.05, "sharpe": 1.0},
    )

    row = RunsDB(get_runs_db_path(tmp_path)).get_run(run_dir.name)

    assert row is not None
    assert row["run_id"] == run_dir.name
    assert row["strategy_id"] == "dummy"
    assert row["run_score"] == 0.65


def test_run_repository_backfills_missing_sqlite_from_filesystem(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_a", total_return=0.1)

    result = build_run_index(tmp_path)

    assert len(result.index) == 1
    assert (tmp_path / "runs.sqlite").exists()
    db_row = RunsDB(tmp_path / "runs.sqlite").get_run("20240101_120000_a")
    assert db_row is not None
    assert db_row["run_id"] == "20240101_120000_a"


def test_run_repository_falls_back_to_filesystem_when_sqlite_is_corrupt(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_a", total_return=0.1)
    (tmp_path / "runs.sqlite").write_text("not a sqlite database", encoding="utf-8")

    result = build_run_index(tmp_path)

    assert len(result.index) == 1
    assert result.index.iloc[0]["run_id"] == "20240101_120000_a"
    assert any("sqlite_run_index_failed" in warning for warning in result.warnings)


def test_update_run_metadata_syncs_json_and_sqlite(tmp_path: Path) -> None:
    run_dir = write_fake_run(tmp_path, "20240101_120000_a", total_return=0.1)
    build_run_index(tmp_path)

    update_run_metadata(run_dir, {"title": "Reviewed", "favorite": True, "tags": ["review"]})

    row = RunsDB(tmp_path / "runs.sqlite").get_run("20240101_120000_a")
    metadata = json.loads((run_dir / "metadata.json").read_text(encoding="utf-8"))
    assert row is not None
    assert row["title"] == "Reviewed"
    assert row["favorite"] is True
    assert row["tags"] == "review"
    assert metadata["title"] == "Reviewed"


def test_build_batch_index_backfills_sqlite_from_batch_metadata(tmp_path: Path) -> None:
    batches_dir = tmp_path / "batches"
    batch_dir = batches_dir / "batch_a"
    batch_dir.mkdir(parents=True)
    (batch_dir / "batch_metadata.json").write_text(
        json.dumps(
            {
                "batch_id": "batch_a",
                "title": "Batch A",
                "status": "completed",
                "total_runs": 2,
                "succeeded_runs": 2,
                "failed_runs": 0,
                "created_at": "2024-01-01 12:00:00",
                "best_run_id": "run_best",
                "tags": ["grid"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    frame = build_batch_index(batches_dir)

    assert frame.iloc[0]["batch_id"] == "batch_a"
    assert (tmp_path / "runs.sqlite").exists()
    row = RunsDB(tmp_path / "runs.sqlite").get_batch("batch_a")
    assert row is not None
    assert row["title"] == "Batch A"
    assert row["best_run_id"] == "run_best"
