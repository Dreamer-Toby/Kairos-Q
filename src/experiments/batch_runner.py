from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import json
import pandas as pd

from src.analysis.db import RunsDB, get_runs_db_path
from src.analysis.best_run import calculate_run_score
from src.analysis.run_exporter import export_backtest_run
from src.analysis.run_metadata import load_run_metadata, update_run_metadata
from src.config import BATCHES_DIR, RUNS_DIR
from src.experiments.parameter_grid import apply_parameter_set, expand_parameter_grid
from src.logging import get_logger


logger = get_logger(__name__)


@dataclass
class BatchRunPayload:
    strategy_id: str
    config: Mapping[str, Any]
    result: Any
    performance_summary: Mapping[str, Any]
    benchmark: pd.DataFrame | None = None
    rebalance_audit: pd.DataFrame | None = None
    data_quality: pd.DataFrame | None = None
    report_path: Path | None = None


@dataclass
class BatchRunResult:
    batch_id: str
    batch_dir: Path
    summary: pd.DataFrame
    metadata: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


class BatchRunner:
    """Sequentially run a small parameter grid and export each run artifact."""

    def __init__(
        self,
        *,
        runs_dir: Path | str = RUNS_DIR,
        batches_dir: Path | str = BATCHES_DIR,
        run_callable: Callable[[dict[str, Any]], BatchRunPayload],
    ) -> None:
        self.runs_dir = Path(runs_dir)
        self.batches_dir = Path(batches_dir)
        self.run_callable = run_callable

    def run(
        self,
        *,
        base_config: Mapping[str, Any],
        parameter_grid: Mapping[str, Sequence[Any]],
        batch_id: str | None = None,
        batch_title: str = "",
        batch_notes: str = "",
        batch_tags: Sequence[str] | None = None,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> BatchRunResult:
        batch_id = batch_id or _batch_id()
        batch_dir = self.batches_dir / batch_id
        batch_dir.mkdir(parents=True, exist_ok=True)
        parameter_sets = expand_parameter_grid(parameter_grid)
        rows: list[dict[str, Any]] = []
        warnings: list[str] = []
        metadata = _initial_metadata(
            batch_id=batch_id,
            title=batch_title,
            notes=batch_notes,
            tags=list(batch_tags or []),
            base_config=base_config,
            parameter_grid=parameter_grid,
            total_runs=len(parameter_sets),
        )
        _write_batch_metadata(batch_dir / "batch_metadata.json", metadata)
        logger.info("batch_start batch_id=%s total_runs=%s", batch_id, len(parameter_sets))

        for index, parameter_set in enumerate(parameter_sets, start=1):
            _emit_progress(
                progress_callback,
                batch_id=batch_id,
                total_runs=len(parameter_sets),
                completed_runs=len(rows),
                failed_runs=sum(row["status"] == "error" for row in rows),
                current_parameter_set=parameter_set,
                recent_error="",
            )
            run_config = apply_parameter_set(base_config, parameter_set)
            try:
                logger.info("batch_run_start batch_id=%s index=%s parameter_set=%s", batch_id, index, parameter_set)
                payload = self.run_callable(run_config)
                run_dir = export_backtest_run(
                    base_dir=self.runs_dir,
                    strategy_id=payload.strategy_id,
                    config=payload.config,
                    result=payload.result,
                    performance_summary=payload.performance_summary,
                    benchmark=payload.benchmark,
                    rebalance_audit=payload.rebalance_audit,
                    data_quality=payload.data_quality,
                    report_path=payload.report_path,
                )
                _annotate_run_metadata(run_dir, batch_id, parameter_set)
                row = _summary_row(
                    batch_id=batch_id,
                    run_id=run_dir.name,
                    status="ok",
                    parameter_set=parameter_set,
                    error="",
                    metrics=payload.performance_summary,
                )
                logger.info("batch_run_success batch_id=%s index=%s run_id=%s", batch_id, index, run_dir.name)
            except Exception as exc:  # noqa: BLE001 - one failed experiment must not stop the batch.
                warning = f"batch_run_failed:{parameter_set}:{exc}"
                warnings.append(warning)
                logger.exception("batch_run_failed batch_id=%s index=%s parameter_set=%s error=%s", batch_id, index, parameter_set, exc)
                row = _summary_row(
                    batch_id=batch_id,
                    run_id="",
                    status="error",
                    parameter_set=parameter_set,
                    error=str(exc),
                    metrics={},
                )
            rows.append(row)
            metadata.update(_metadata_counts(rows))
            metadata["warnings"] = list(warnings)
            metadata["status"] = _batch_status(rows, running=True)
            _write_batch_metadata(batch_dir / "batch_metadata.json", metadata)
            _emit_progress(
                progress_callback,
                batch_id=batch_id,
                total_runs=len(parameter_sets),
                completed_runs=index,
                failed_runs=sum(row["status"] == "error" for row in rows),
                current_parameter_set=parameter_set,
                recent_error=row["error"],
            )

        summary = pd.DataFrame(rows, columns=_summary_columns())
        _write_batch_summary(batch_dir / "batch_summary.csv", summary)
        metadata.update(_metadata_counts(rows))
        metadata["completed_at"] = _now_text()
        metadata["status"] = _batch_status(rows, running=False)
        metadata["best_metric"] = "run_score"
        metadata["best_run_id"] = _best_run_id(summary, "run_score")
        metadata["warnings"] = list(warnings)
        _write_batch_metadata(batch_dir / "batch_metadata.json", metadata)
        try:
            from src.analysis.batch_report import build_batch_report, export_batch_report_markdown

            report = build_batch_report(batch_id, batches_dir=self.batches_dir, runs_dir=self.runs_dir)
            export_batch_report_markdown(report, batch_dir / "batch_report.md")
        except Exception as exc:  # noqa: BLE001 - report export must not invalidate the batch results.
            warnings.append(f"batch_report_failed:{exc}")
            metadata["warnings"] = list(warnings)
            _write_batch_metadata(batch_dir / "batch_metadata.json", metadata)
        _sync_batch_to_sqlite(self.batches_dir, metadata, warnings)
        logger.info("batch_completed batch_id=%s status=%s succeeded=%s failed=%s", batch_id, metadata["status"], metadata["succeeded_runs"], metadata["failed_runs"])
        return BatchRunResult(batch_id=batch_id, batch_dir=batch_dir, summary=summary, metadata=metadata, warnings=warnings)


def run_batch(
    *,
    base_config: Mapping[str, Any],
    parameter_grid: Mapping[str, Sequence[Any]],
    run_callable: Callable[[dict[str, Any]], BatchRunPayload],
    runs_dir: Path | str = RUNS_DIR,
    batches_dir: Path | str = BATCHES_DIR,
    batch_id: str | None = None,
    batch_title: str = "",
    batch_notes: str = "",
    batch_tags: Sequence[str] | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> BatchRunResult:
    return BatchRunner(runs_dir=runs_dir, batches_dir=batches_dir, run_callable=run_callable).run(
        base_config=base_config,
        parameter_grid=parameter_grid,
        batch_id=batch_id,
        batch_title=batch_title,
        batch_notes=batch_notes,
        batch_tags=batch_tags,
        progress_callback=progress_callback,
    )


def _annotate_run_metadata(run_dir: Path, batch_id: str, parameter_set: Mapping[str, Any]) -> None:
    existing = load_run_metadata(run_dir)
    tags = list(existing.tags)
    batch_tag = f"batch:{batch_id}"
    if batch_tag not in tags:
        tags.append(batch_tag)
    update_run_metadata(
        run_dir,
        {
            "tags": tags,
            "batch_id": batch_id,
            "parameter_set": dict(parameter_set),
        },
    )


def _summary_row(
    *,
    batch_id: str,
    run_id: str,
    status: str,
    parameter_set: Mapping[str, Any],
    error: str,
    metrics: Mapping[str, Any],
) -> dict[str, Any]:
    row = {
        "batch_id": batch_id,
        "run_id": run_id,
        "status": status,
        "parameter_set": dict(parameter_set),
        "error": error,
        "total_return": _number(metrics.get("total_return")),
        "max_drawdown": _number(metrics.get("max_drawdown")),
        "sharpe": _number(metrics.get("sharpe")),
        "sortino": _number(metrics.get("sortino")),
        "annual_return": _number(metrics.get("annual_return")),
    }
    row["run_score"] = calculate_run_score(row)
    return row


def _summary_columns() -> list[str]:
    return [
        "batch_id",
        "run_id",
        "status",
        "parameter_set",
        "error",
        "total_return",
        "max_drawdown",
        "sharpe",
        "sortino",
        "annual_return",
        "run_score",
    ]


def _write_batch_summary(path: Path, summary: pd.DataFrame) -> None:
    frame = summary.copy()
    if "parameter_set" in frame.columns:
        frame["parameter_set"] = frame["parameter_set"].apply(lambda value: json.dumps(value, ensure_ascii=False))
    frame.to_csv(path, index=False, encoding="utf-8-sig")


def _initial_metadata(
    *,
    batch_id: str,
    title: str,
    notes: str,
    tags: list[str],
    base_config: Mapping[str, Any],
    parameter_grid: Mapping[str, Sequence[Any]],
    total_runs: int,
) -> dict[str, Any]:
    return {
        "batch_id": batch_id,
        "title": title,
        "notes": notes,
        "tags": tags,
        "created_at": _now_text(),
        "completed_at": None,
        "status": "running",
        "total_runs": int(total_runs),
        "succeeded_runs": 0,
        "failed_runs": 0,
        "base_config_summary": _base_config_summary(base_config),
        "parameter_grid": {str(key): list(value) for key, value in parameter_grid.items()},
        "best_run_id": None,
        "best_metric": "run_score",
        "warnings": [],
    }


def _base_config_summary(base_config: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "strategy_id": base_config.get("strategy_id"),
        "symbols": base_config.get("symbols"),
        "start_date": base_config.get("start_date"),
        "end_date": base_config.get("end_date"),
        "initial_cash": base_config.get("initial_cash"),
        "commission": base_config.get("commission"),
        "data_provider_id": base_config.get("data_provider_id") or base_config.get("data_provider"),
        "strategy_params": base_config.get("strategy_params", {}),
        "benchmark": base_config.get("benchmark") or base_config.get("benchmark_config", {}),
    }


def _metadata_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    succeeded = sum(row["status"] == "ok" for row in rows)
    failed = sum(row["status"] == "error" for row in rows)
    return {"succeeded_runs": int(succeeded), "failed_runs": int(failed)}


def _batch_status(rows: list[dict[str, Any]], *, running: bool) -> str:
    if running:
        return "running"
    if not rows:
        return "failed"
    failed = sum(row["status"] == "error" for row in rows)
    if failed == len(rows):
        return "failed"
    if failed:
        return "completed_with_errors"
    return "completed"


def _write_batch_metadata(path: Path, metadata: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(_serialize(metadata), ensure_ascii=False, indent=2), encoding="utf-8")


def _best_run_id(summary: pd.DataFrame, metric: str) -> str | None:
    if summary.empty or metric not in summary.columns or "run_id" not in summary.columns:
        return None
    rows = summary[summary["status"].astype(str) == "ok"].copy()
    rows[metric] = pd.to_numeric(rows[metric], errors="coerce")
    rows = rows.dropna(subset=[metric])
    if rows.empty:
        return None
    rows = rows.sort_values(metric, ascending=False)
    return str(rows.iloc[0]["run_id"])


def _emit_progress(callback: Callable[[dict[str, Any]], None] | None, **payload: Any) -> None:
    if callback is not None:
        callback(payload)


def _serialize(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value


def _number(value: Any) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)


def _batch_id() -> str:
    return f"{datetime.now():%Y%m%d_%H%M%S_%f}_batch"


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sync_batch_to_sqlite(batches_dir: Path, metadata: Mapping[str, Any], warnings: list[str]) -> None:
    try:
        RunsDB(get_runs_db_path(batches_dir)).upsert_batch_record(metadata)
    except Exception as exc:  # noqa: BLE001 - batch files remain the source fallback.
        warnings.append(f"batch_sqlite_sync_failed:{exc}")
