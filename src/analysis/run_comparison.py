from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd

from src.analysis.run_index import RUN_INDEX_COLUMNS, RunRepository


COMPARISON_METRIC_COLUMNS = [
    "run_id",
    "strategy_id",
    "total_return",
    "annual_return",
    "max_drawdown",
    "max_drawdown_duration_days",
    "sharpe",
    "sortino",
    "omega",
    "monthly_win_rate",
    "longest_losing_months",
    "payoff_ratio",
    "profit_factor",
    "trade_win_rate",
    "benchmark_total_return",
    "strategy_excess_return",
    "run_score",
    "order_count",
    "rebalance_count",
    "rejected_order_count",
    "partially_filled_order_count",
]


@dataclass
class RunComparisonResult:
    comparison_metrics: pd.DataFrame
    comparison_equity_curve: pd.DataFrame
    comparison_drawdown: pd.DataFrame
    ranking: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


class RunComparisonBuilder:
    """Build side-by-side comparisons for exported backtest runs."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)
        self.repository = RunRepository(self.base_dir)

    def compare(self, run_ids: Sequence[str]) -> RunComparisonResult:
        selected_ids = list(dict.fromkeys(str(run_id) for run_id in run_ids if str(run_id).strip()))
        if not selected_ids:
            return RunComparisonResult(
                comparison_metrics=pd.DataFrame(columns=COMPARISON_METRIC_COLUMNS),
                comparison_equity_curve=pd.DataFrame(),
                comparison_drawdown=pd.DataFrame(),
                ranking=pd.DataFrame(),
                warnings=[],
            )

        index_result = self.repository.build_index()
        run_index = index_result.index
        metrics = self._metrics_for_runs(run_index, selected_ids)
        equity_curves, warnings = self._load_equity_curves(selected_ids)
        warnings = [*_warnings_for_selected_runs(run_index, selected_ids), *warnings]
        comparison_equity = _align_curves(equity_curves)
        drawdown = _drawdown_frame(comparison_equity)
        ranking = _ranking(metrics)
        return RunComparisonResult(
            comparison_metrics=metrics,
            comparison_equity_curve=comparison_equity,
            comparison_drawdown=drawdown,
            ranking=ranking,
            warnings=warnings,
        )

    def _metrics_for_runs(self, run_index: pd.DataFrame, run_ids: list[str]) -> pd.DataFrame:
        if run_index.empty:
            return pd.DataFrame(columns=COMPARISON_METRIC_COLUMNS)
        if not set(RUN_INDEX_COLUMNS).issubset(run_index.columns):
            return pd.DataFrame(columns=COMPARISON_METRIC_COLUMNS)
        rows = run_index[run_index["run_id"].astype(str).isin(run_ids)].copy()
        if rows.empty:
            return pd.DataFrame(columns=COMPARISON_METRIC_COLUMNS)
        rows["_order"] = rows["run_id"].map({run_id: index for index, run_id in enumerate(run_ids)})
        rows = rows.sort_values("_order")
        return rows[COMPARISON_METRIC_COLUMNS].reset_index(drop=True)

    def _load_equity_curves(self, run_ids: list[str]) -> tuple[dict[str, pd.Series], list[str]]:
        curves: dict[str, pd.Series] = {}
        warnings: list[str] = []
        for run_id in run_ids:
            path = self.base_dir / run_id / "equity_curve.csv"
            if not path.exists():
                warnings.append(f"{run_id}: missing_equity_curve.csv")
                continue
            try:
                frame = pd.read_csv(path)
                curves[run_id] = _equity_series(frame)
            except Exception as exc:  # noqa: BLE001 - skip bad runs and keep comparing the rest.
                warnings.append(f"{run_id}: invalid_equity_curve.csv:{exc}")
        return curves, warnings


def compare_runs(base_dir: Path | str, run_ids: Sequence[str]) -> RunComparisonResult:
    return RunComparisonBuilder(base_dir).compare(run_ids)


def _equity_series(frame: pd.DataFrame) -> pd.Series:
    if frame.empty:
        raise ValueError("empty equity_curve")
    if "date" not in frame.columns or "value" not in frame.columns:
        raise ValueError("equity_curve must contain date and value")
    series = pd.Series(pd.to_numeric(frame["value"], errors="coerce").values, index=pd.to_datetime(frame["date"]), dtype=float)
    series = series.replace([np.inf, -np.inf], np.nan).dropna().sort_index()
    if series.empty:
        raise ValueError("equity_curve has no valid value")
    return series


def _align_curves(curves: dict[str, pd.Series]) -> pd.DataFrame:
    if not curves:
        return pd.DataFrame()
    aligned = pd.concat(curves, axis=1, join="inner").dropna()
    if aligned.empty:
        return pd.DataFrame(columns=["date", *curves.keys()])
    aligned.index.name = "date"
    result = aligned.reset_index()
    result["date"] = pd.to_datetime(result["date"]).dt.strftime("%Y-%m-%d")
    return result


def _drawdown_frame(equity_curve: pd.DataFrame) -> pd.DataFrame:
    if equity_curve.empty or "date" not in equity_curve.columns:
        return pd.DataFrame()
    drawdown = equity_curve.copy()
    for column in [column for column in drawdown.columns if column != "date"]:
        values = pd.to_numeric(drawdown[column], errors="coerce")
        drawdown[column] = values / values.cummax() - 1.0
    return drawdown


def _ranking(metrics: pd.DataFrame) -> pd.DataFrame:
    if metrics.empty:
        return pd.DataFrame(
            columns=[
                "run_id",
                "total_return_rank",
                "max_drawdown_rank",
                "sharpe_rank",
                "strategy_excess_return_rank",
                "run_score_rank",
            ]
        )
    ranking = pd.DataFrame({"run_id": metrics["run_id"].astype(str)})
    ranking["total_return_rank"] = _rank(metrics, "total_return", ascending=False)
    ranking["max_drawdown_rank"] = _rank(metrics, "max_drawdown", ascending=False)
    ranking["sharpe_rank"] = _rank(metrics, "sharpe", ascending=False)
    ranking["strategy_excess_return_rank"] = _rank(metrics, "strategy_excess_return", ascending=False)
    ranking["run_score_rank"] = _rank(metrics, "run_score", ascending=False)
    return ranking


def _rank(metrics: pd.DataFrame, column: str, *, ascending: bool) -> pd.Series:
    if column not in metrics.columns:
        return pd.Series([pd.NA] * len(metrics), dtype="Int64")
    return pd.to_numeric(metrics[column], errors="coerce").rank(method="min", ascending=ascending).astype("Int64")


def _warnings_for_selected_runs(run_index: pd.DataFrame, run_ids: list[str]) -> list[str]:
    if run_index.empty or "run_id" not in run_index.columns or "warnings" not in run_index.columns:
        return []
    rows = run_index[run_index["run_id"].astype(str).isin(run_ids)]
    warnings: list[str] = []
    for _, row in rows.iterrows():
        value = row.get("warnings")
        if isinstance(value, list):
            warnings.extend(f"{row['run_id']}: {warning}" for warning in value)
        elif value:
            warnings.append(f"{row['run_id']}: {value}")
    return warnings
