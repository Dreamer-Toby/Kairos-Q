from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

import json
import warnings
import pandas as pd

from src.analysis.db import RunsDB, get_runs_db_path
from src.analysis.trade_stats import calculate_trade_stats
from src.recovery import VersionTracker


def export_backtest_run(
    *,
    base_dir: Path,
    strategy_id: str,
    config: Mapping[str, Any],
    result: Any,
    performance_summary: Mapping[str, Any],
    benchmark: pd.DataFrame | None = None,
    rebalance_audit: pd.DataFrame | None = None,
    data_quality: pd.DataFrame | None = None,
    report_path: Path | None = None,
) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    run_dir = _create_unique_run_dir(base_dir, strategy_id)

    _write_json(run_dir / "config.json", _serialize(config))
    _write_frame(run_dir / "equity_curve.csv", _frame(getattr(result, "equity_curve", None)))
    _write_frame(run_dir / "position_history.csv", _frame(getattr(result, "position_history", None)))
    orders = _frame(getattr(result, "orders", None))
    trades = _frame(getattr(result, "trades", None))
    _write_frame(run_dir / "orders.csv", orders)
    _write_frame(run_dir / "trades.csv", trades)
    _write_frame(run_dir / "rebalances.csv", _frame(getattr(result, "rebalances", None)))
    _write_frame(run_dir / "rebalance_plans.csv", _frame(getattr(result, "rebalance_plans", None)))
    _write_frame(run_dir / "rebalance_audit.csv", _frame(rebalance_audit))
    summary = dict(performance_summary)
    summary.update(calculate_trade_stats(orders, trades))
    _write_json(run_dir / "performance_summary.json", _serialize(summary))
    if benchmark is not None:
        _write_frame(run_dir / "benchmark.csv", benchmark)
    if data_quality is not None:
        _write_frame(run_dir / "data_quality.csv", data_quality)
    if report_path is not None and report_path.exists():
        (run_dir / report_path.name).write_bytes(report_path.read_bytes())
    VersionTracker().write_version_info(run_dir)
    _sync_run_to_sqlite(base_dir, run_dir)
    return run_dir


def _run_id(strategy_id: str) -> str:
    return f"{datetime.now():%Y%m%d_%H%M%S_%f}_{strategy_id}"


def _create_unique_run_dir(base_dir: Path, strategy_id: str) -> Path:
    run_id = _run_id(strategy_id)
    for attempt in range(100):
        suffix = "" if attempt == 0 else f"_{attempt:02d}"
        run_dir = base_dir / f"{run_id}{suffix}"
        try:
            run_dir.mkdir(parents=True, exist_ok=False)
            return run_dir
        except FileExistsError:
            continue
    raise FileExistsError(f"无法创建唯一 run 目录: {base_dir / run_id}")


def _frame(value: Any) -> pd.DataFrame:
    if isinstance(value, pd.DataFrame):
        return value.copy()
    return pd.DataFrame()


def _write_frame(path: Path, frame: pd.DataFrame) -> None:
    if frame.empty:
        frame.to_csv(path, index=False, encoding="utf-8-sig")
        return
    frame = frame.copy()
    for column in frame.columns:
        frame[column] = frame[column].apply(_serialize_scalar)
    frame.to_csv(path, index=False, encoding="utf-8-sig")


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _serialize(value: Any) -> Any:
    if is_dataclass(value):
        return _serialize(asdict(value))
    if isinstance(value, dict):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_serialize(item) for item in value]
    if isinstance(value, tuple):
        return [_serialize(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.DataFrame):
        return value.to_dict(orient="records")
    if isinstance(value, pd.Series):
        return value.to_dict()
    if isinstance(value, (pd.Timestamp, datetime)):
        return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S")
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value


def _serialize_scalar(value: Any) -> Any:
    serialized = _serialize(value)
    if isinstance(serialized, (dict, list)):
        return json.dumps(serialized, ensure_ascii=False)
    return serialized


def _sync_run_to_sqlite(base_dir: Path, run_dir: Path) -> None:
    try:
        from src.analysis.run_index import build_run_metadata_from_dir

        record = build_run_metadata_from_dir(run_dir)
        RunsDB(get_runs_db_path(base_dir)).upsert_run_record(record.to_row())
    except Exception as exc:  # noqa: BLE001 - files remain the source of truth if SQLite is unavailable.
        warnings.warn(f"SQLite run 索引写入失败: {run_dir.name}: {exc}", RuntimeWarning, stacklevel=2)
