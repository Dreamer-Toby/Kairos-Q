from __future__ import annotations

from typing import Any

import pandas as pd

from src.analysis.experiment_comparison import parse_parameter_set


SUPPORTED_SENSITIVITY_METRICS = {
    "total_return",
    "annual_return",
    "sharpe",
    "sortino",
    "max_drawdown",
    "run_score",
}


def parameter_sensitivity_heatmap(
    batch_results: pd.DataFrame,
    param_x: str,
    param_y: str,
    metric: str,
) -> pd.DataFrame:
    """Build a param_x by param_y metric table from batch results."""

    if metric not in SUPPORTED_SENSITIVITY_METRICS:
        raise ValueError(f"不支持的敏感性指标: {metric}")
    if batch_results is None or batch_results.empty:
        return pd.DataFrame()
    if "parameter_set" not in batch_results.columns or metric not in batch_results.columns:
        return pd.DataFrame()
    frame = batch_results.copy()
    frame["_param_x"] = frame["parameter_set"].apply(lambda value: _param_value(value, param_x))
    frame["_param_y"] = frame["parameter_set"].apply(lambda value: _param_value(value, param_y))
    frame[metric] = pd.to_numeric(frame[metric], errors="coerce")
    frame = frame.dropna(subset=["_param_x", "_param_y", metric])
    if frame.empty:
        return pd.DataFrame()
    pivot = frame.pivot_table(index="_param_y", columns="_param_x", values=metric, aggfunc="mean")
    pivot.index.name = param_y
    pivot.columns.name = param_x
    return pivot.sort_index().sort_index(axis=1)


def _param_value(parameter_set: Any, parameter_name: str) -> Any:
    parsed = parse_parameter_set(parameter_set)
    if parameter_name in parsed:
        return parsed[parameter_name]
    dotted_suffix = f".{parameter_name}"
    for key, value in parsed.items():
        if str(key).endswith(dotted_suffix):
            return value
    return None
