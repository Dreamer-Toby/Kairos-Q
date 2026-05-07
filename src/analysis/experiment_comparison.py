from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import json
import pandas as pd

from src.analysis.run_index import RunRepository
from src.analysis.multiple_testing import build_multiple_testing_frame
from src.config import BATCHES_DIR, RUNS_DIR


EXPERIMENT_METRICS = ["total_return", "max_drawdown", "sharpe", "sortino", "annual_return", "run_score"]


@dataclass
class ExperimentComparisonResult:
    batch_id: str
    experiment_summary: pd.DataFrame
    parameter_effect_summary: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


def list_batches(batches_dir: Path | str = BATCHES_DIR) -> list[str]:
    try:
        from src.analysis.batch_report import build_batch_index

        frame = build_batch_index(batches_dir)
        if not frame.empty and "batch_id" in frame.columns:
            return frame["batch_id"].dropna().astype(str).tolist()
    except Exception:
        pass
    directory = Path(batches_dir)
    if not directory.exists():
        return []
    return sorted([path.name for path in directory.iterdir() if path.is_dir()], reverse=True)


def load_batch_summary(batch_id: str, batches_dir: Path | str = BATCHES_DIR) -> pd.DataFrame:
    path = Path(batches_dir) / str(batch_id) / "batch_summary.csv"
    if not path.exists():
        raise FileNotFoundError(f"batch_summary.csv 不存在: {path}")
    try:
        frame = pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    if "parameter_set" in frame.columns:
        frame["parameter_set"] = frame["parameter_set"].apply(parse_parameter_set)
    return frame


def compare_experiment(
    batch_id: str,
    *,
    batches_dir: Path | str = BATCHES_DIR,
    runs_dir: Path | str = RUNS_DIR,
    sort_by: str = "run_score",
    parameter_name: str | None = None,
) -> ExperimentComparisonResult:
    warnings: list[str] = []
    try:
        summary = load_batch_summary(batch_id, batches_dir)
    except Exception as exc:  # noqa: BLE001
        return ExperimentComparisonResult(
            batch_id=str(batch_id),
            experiment_summary=pd.DataFrame(),
            parameter_effect_summary=pd.DataFrame(),
            warnings=[f"load_batch_summary_failed:{exc}"],
        )

    run_index = RunRepository(runs_dir).build_index().index
    experiment_summary = merge_run_index_metrics(summary, run_index)
    if "sharpe" in experiment_summary.columns:
        annotated = build_multiple_testing_frame(experiment_summary, sharpe_column="sharpe")
        if not annotated.empty:
            experiment_summary = annotated
    if sort_by in experiment_summary.columns:
        ascending = sort_by == "max_drawdown"
        experiment_summary = experiment_summary.sort_values(sort_by, ascending=ascending, na_position="last").reset_index(drop=True)

    parameter_effect = pd.DataFrame()
    if parameter_name:
        parameter_effect = build_parameter_effect_summary(experiment_summary, parameter_name)
        if parameter_effect.empty:
            warnings.append(f"parameter_not_found:{parameter_name}")

    return ExperimentComparisonResult(
        batch_id=str(batch_id),
        experiment_summary=experiment_summary,
        parameter_effect_summary=parameter_effect,
        warnings=warnings,
    )


def merge_run_index_metrics(batch_summary: pd.DataFrame, run_index: pd.DataFrame) -> pd.DataFrame:
    if batch_summary.empty:
        return pd.DataFrame()
    result = batch_summary.copy()
    if run_index.empty or "run_id" not in run_index.columns or "run_id" not in result.columns:
        return result

    index_columns = [
        column
        for column in [
            "run_id",
            "strategy_id",
            "total_return",
            "annual_return",
            "max_drawdown",
            "sharpe",
            "sortino",
            "strategy_excess_return",
            "run_score",
            "order_count",
            "rebalance_count",
            "rejected_order_count",
            "partially_filled_order_count",
        ]
        if column in run_index.columns
    ]
    merged = result.merge(run_index[index_columns], on="run_id", how="left", suffixes=("", "_index"))
    for metric in EXPERIMENT_METRICS:
        index_metric = f"{metric}_index"
        if index_metric in merged.columns:
            merged[metric] = merged[metric].combine_first(merged[index_metric]) if metric in merged.columns else merged[index_metric]
            merged = merged.drop(columns=[index_metric])
    return merged


def build_parameter_effect_summary(experiment_summary: pd.DataFrame, parameter_name: str) -> pd.DataFrame:
    if experiment_summary.empty or "parameter_set" not in experiment_summary.columns:
        return pd.DataFrame()
    frame = experiment_summary.copy()
    frame[parameter_name] = frame["parameter_set"].apply(lambda value: _param_value(value, parameter_name))
    frame = frame[frame[parameter_name].notna()]
    if frame.empty:
        return pd.DataFrame()
    aggregations = {metric: "mean" for metric in EXPERIMENT_METRICS if metric in frame.columns}
    result = frame.groupby(parameter_name, dropna=True).agg(aggregations).reset_index()
    result["run_count"] = frame.groupby(parameter_name).size().values
    return result


def parse_parameter_set(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if value is None or pd.isna(value):
        return {}
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _param_value(parameter_set: Any, parameter_name: str) -> Any:
    parsed = parse_parameter_set(parameter_set)
    if parameter_name in parsed:
        return parsed[parameter_name]
    dotted_suffix = f".{parameter_name}"
    for key, value in parsed.items():
        if str(key).endswith(dotted_suffix):
            return value
    return None
