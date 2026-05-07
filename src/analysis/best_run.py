from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import pandas as pd


BEST_RUN_COLUMNS = [
    "current_run_id",
    "best_run_id",
    "metric",
    "current_value",
    "best_value",
    "difference",
    "is_current_best",
    "current_rank",
    "total_candidates",
]

SUPPORTED_BEST_METRICS = {
    "total_return",
    "annual_return",
    "sharpe",
    "max_drawdown",
    "strategy_excess_return",
    "run_score",
}


@dataclass
class BestRunResult:
    summary: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


def compare_current_to_best(
    run_index: pd.DataFrame,
    current_run_id: str,
    *,
    metric: str = "run_score",
    same_strategy: bool = False,
    same_symbols: bool = False,
    same_benchmark_type: bool = False,
    exclude_archived: bool = True,
) -> BestRunResult:
    warnings: list[str] = []
    if metric not in SUPPORTED_BEST_METRICS:
        raise ValueError(f"不支持的 best run 指标: {metric}")
    if run_index.empty or "run_id" not in run_index.columns:
        return BestRunResult(summary=pd.DataFrame(columns=BEST_RUN_COLUMNS), warnings=["run_index_empty"])

    current_rows = run_index[run_index["run_id"].astype(str) == str(current_run_id)]
    if current_rows.empty:
        return BestRunResult(summary=pd.DataFrame(columns=BEST_RUN_COLUMNS), warnings=[f"current_run_not_found:{current_run_id}"])
    current = current_rows.iloc[0]

    candidates = run_index.copy()
    if exclude_archived and "archived" in candidates.columns:
        candidates = candidates[~candidates["archived"].fillna(False).astype(bool)]
    if same_strategy and "strategy_id" in candidates.columns:
        candidates = candidates[candidates["strategy_id"].astype(str) == str(current.get("strategy_id", ""))]
    if same_symbols and "symbols" in candidates.columns:
        candidates = candidates[candidates["symbols"].astype(str) == str(current.get("symbols", ""))]
    if same_benchmark_type and "benchmark_type" in candidates.columns:
        candidates = candidates[candidates["benchmark_type"].astype(str) == str(current.get("benchmark_type", ""))]
    if metric not in candidates.columns:
        return BestRunResult(summary=pd.DataFrame(columns=BEST_RUN_COLUMNS), warnings=[f"metric_missing:{metric}"])

    values = pd.to_numeric(candidates[metric], errors="coerce")
    candidates = candidates.assign(_metric_value=values).dropna(subset=["_metric_value"])
    if candidates.empty:
        return BestRunResult(summary=pd.DataFrame(columns=BEST_RUN_COLUMNS), warnings=[f"no_valid_candidates:{metric}"])

    ascending = _ascending_for_metric(metric)
    candidates = candidates.sort_values(["_metric_value", "run_id"], ascending=[ascending, True]).reset_index(drop=True)
    best = candidates.iloc[0]
    current_in_candidates = candidates[candidates["run_id"].astype(str) == str(current_run_id)]
    if current_in_candidates.empty:
        warnings.append("current_run_excluded_from_candidates")
        current_value = _number(current.get(metric))
        current_rank = pd.NA
    else:
        current_value = float(current_in_candidates.iloc[0]["_metric_value"])
        current_rank = int(current_in_candidates.index[0]) + 1

    best_value = float(best["_metric_value"])
    difference = None if current_value is None else float(current_value - best_value)
    row = {
        "current_run_id": str(current_run_id),
        "best_run_id": str(best["run_id"]),
        "metric": metric,
        "current_value": current_value,
        "best_value": best_value,
        "difference": difference,
        "is_current_best": bool(str(best["run_id"]) == str(current_run_id)),
        "current_rank": current_rank,
        "total_candidates": int(len(candidates)),
    }
    return BestRunResult(summary=pd.DataFrame([row], columns=BEST_RUN_COLUMNS), warnings=warnings)


def calculate_run_score(row: pd.Series | dict[str, object]) -> float | None:
    annual_return = _number(row.get("annual_return"))
    max_drawdown = _number(row.get("max_drawdown"))
    sharpe = _number(row.get("sharpe"))
    if annual_return is None or max_drawdown is None or sharpe is None:
        return None
    return float(annual_return - abs(max_drawdown) + 0.5 * sharpe)


def add_run_score(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        result = frame.copy()
        result["run_score"] = pd.Series(dtype=float)
        return result
    result = frame.copy()
    result["run_score"] = result.apply(calculate_run_score, axis=1)
    return result


def _ascending_for_metric(metric: str) -> bool:
    if metric == "max_drawdown":
        return False
    return False


def _number(value: object) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)
