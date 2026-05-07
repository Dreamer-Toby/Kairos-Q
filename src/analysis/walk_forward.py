from __future__ import annotations

import ast
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import pandas as pd

from src.analysis.best_run import calculate_run_score
from src.analysis.performance import analyze_performance
from src.analysis.run_exporter import export_backtest_run
from src.config import BATCHES_DIR, RUNS_DIR
from src.experiments.batch_runner import BatchRunPayload, BatchRunner
from src.experiments.parameter_grid import apply_parameter_set


@dataclass
class WalkForwardWindowResult:
    window_index: int
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    train_batch_id: str
    train_best_run_id: str | None
    selected_parameter_set: dict[str, Any]
    train_metrics: dict[str, Any]
    test_run_id: str | None
    test_metrics: dict[str, Any]
    status: str
    warnings: list[str] = field(default_factory=list)

    def to_row(self) -> dict[str, Any]:
        row = {
            "window_index": self.window_index,
            "train_start": self.train_start,
            "train_end": self.train_end,
            "test_start": self.test_start,
            "test_end": self.test_end,
            "train_batch_id": self.train_batch_id,
            "train_best_run_id": self.train_best_run_id,
            "selected_parameter_set": self.selected_parameter_set,
            "test_run_id": self.test_run_id,
            "status": self.status,
            "warnings": list(self.warnings),
        }
        row.update(_window_metric_columns("train", self.train_metrics))
        row.update(_window_metric_columns("test", self.test_metrics))
        return row


@dataclass
class WalkForwardResult:
    walk_forward_id: str
    window_summary: pd.DataFrame
    combined_oos_equity_curve: pd.DataFrame
    combined_oos_metrics: dict[str, Any]
    windows: list[WalkForwardWindowResult]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "walk_forward_id": self.walk_forward_id,
            "window_summary": self.window_summary.to_dict(orient="records"),
            "combined_oos_equity_curve": self.combined_oos_equity_curve.to_dict(orient="records"),
            "combined_oos_metrics": self.combined_oos_metrics,
            "windows": [window.to_row() for window in self.windows],
            "warnings": list(self.warnings),
        }


class WalkForwardEngine:
    """Rolling walk-forward analysis built on the existing BatchRunner."""

    def __init__(
        self,
        *,
        run_callable: Callable[[dict[str, Any]], BatchRunPayload],
        runs_dir: Path | str = RUNS_DIR,
        batches_dir: Path | str = BATCHES_DIR,
    ) -> None:
        self.run_callable = run_callable
        self.runs_dir = Path(runs_dir)
        self.batches_dir = Path(batches_dir)

    def build_windows(
        self,
        start_date: date | str,
        end_date: date | str,
        *,
        train_window_days: int,
        test_window_days: int,
        step_days: int | None = None,
    ) -> list[dict[str, date]]:
        start = _date(start_date)
        end = _date(end_date)
        if start >= end:
            raise ValueError("start_date 必须早于 end_date")
        if train_window_days <= 0 or test_window_days <= 0:
            raise ValueError("窗口长度必须为正整数")
        step = int(step_days or test_window_days)
        if step <= 0:
            raise ValueError("step_days 必须为正整数")

        windows: list[dict[str, date]] = []
        cursor = start
        while True:
            train_start = cursor
            train_end = train_start + timedelta(days=train_window_days - 1)
            test_start = train_end + timedelta(days=1)
            test_end = test_start + timedelta(days=test_window_days - 1)
            if test_end > end:
                break
            windows.append(
                {
                    "train_start": train_start,
                    "train_end": train_end,
                    "test_start": test_start,
                    "test_end": test_end,
                }
            )
            cursor = cursor + timedelta(days=step)
            if cursor > end:
                break
        return windows

    def run(
        self,
        *,
        base_config: Mapping[str, Any],
        parameter_grid: Mapping[str, Sequence[Any]],
        train_window_days: int,
        test_window_days: int,
        step_days: int | None = None,
        selection_metric: str = "run_score",
        batch_title: str = "",
        batch_notes: str = "",
        batch_tags: Sequence[str] | None = None,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> WalkForwardResult:
        config = dict(base_config)
        start_date = _date(config.get("start_date"))
        end_date = _date(config.get("end_date"))
        windows = self.build_windows(
            start_date,
            end_date,
            train_window_days=train_window_days,
            test_window_days=test_window_days,
            step_days=step_days,
        )
        if not windows:
            raise ValueError("回测区间不足以切分出任何 walk-forward 窗口。")

        walk_forward_id = _walk_forward_id()
        warnings: list[str] = []
        window_results: list[WalkForwardWindowResult] = []
        combined_segments: list[pd.DataFrame] = []
        current_capital = float(config.get("initial_cash") or 1_000_000.0)

        _emit_progress(
            progress_callback,
            walk_forward_id=walk_forward_id,
            total_windows=len(windows),
            completed_windows=0,
            current_window=None,
            current_parameter_set={},
            stage="starting",
            recent_error="",
        )

        for index, window in enumerate(windows, start=1):
            train_batch_id = f"{walk_forward_id}_train_{index:02d}"
            train_config = apply_parameter_set(
                config,
                {
                    "start_date": window["train_start"].isoformat(),
                    "end_date": window["train_end"].isoformat(),
                },
            )
            train_batch = BatchRunner(
                runs_dir=self.runs_dir,
                batches_dir=self.batches_dir,
                run_callable=self.run_callable,
            ).run(
                base_config=train_config,
                parameter_grid=parameter_grid,
                batch_id=train_batch_id,
                batch_title=_append_window_suffix(batch_title, index, "train"),
                batch_notes=batch_notes,
                batch_tags=batch_tags,
            )
            warnings.extend(train_batch.warnings)

            train_summary = train_batch.summary.copy()
            train_ok = _ok_runs(train_summary)
            if train_ok.empty:
                message = f"window_{index}: no successful train runs"
                warnings.append(message)
                window_results.append(
                    WalkForwardWindowResult(
                        window_index=index,
                        train_start=window["train_start"].isoformat(),
                        train_end=window["train_end"].isoformat(),
                        test_start=window["test_start"].isoformat(),
                        test_end=window["test_end"].isoformat(),
                        train_batch_id=train_batch_id,
                        train_best_run_id=None,
                        selected_parameter_set={},
                        train_metrics={},
                        test_run_id=None,
                        test_metrics={},
                        status="error",
                        warnings=[message],
                    )
                )
                _emit_progress(
                    progress_callback,
                    walk_forward_id=walk_forward_id,
                    total_windows=len(windows),
                    completed_windows=index,
                    current_window=window,
                    current_parameter_set={},
                    stage="train_failed",
                    recent_error=message,
                )
                continue

            best_row = _select_best_row(train_ok, selection_metric)
            selected_parameter_set = _parameter_set_from_row(best_row)
            train_metrics = _row_metrics(best_row)
            train_best_run_id = _text_or_none(best_row.get("run_id"))
            train_metrics.setdefault("run_score", _number(best_row.get("run_score")))

            test_config = apply_parameter_set(config, selected_parameter_set)
            test_config = apply_parameter_set(
                test_config,
                {
                    "start_date": window["test_start"].isoformat(),
                    "end_date": window["test_end"].isoformat(),
                    "walk_forward": {
                        "walk_forward_id": walk_forward_id,
                        "window_index": index,
                        "train_batch_id": train_batch_id,
                        "train_start": window["train_start"].isoformat(),
                        "train_end": window["train_end"].isoformat(),
                        "test_start": window["test_start"].isoformat(),
                        "test_end": window["test_end"].isoformat(),
                    },
                },
            )

            try:
                payload = self.run_callable(test_config)
                test_run_dir = export_backtest_run(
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
                test_run_id = test_run_dir.name
                test_metrics = dict(payload.performance_summary)
                test_metrics["run_score"] = calculate_run_score(test_metrics)
                if hasattr(payload.result, "equity_curve"):
                    segment = _oos_segment(payload.result.equity_curve, current_capital, index)
                    if not segment.empty:
                        current_capital = float(segment["value"].iloc[-1])
                        combined_segments.append(segment)
                status = "ok"
                window_warning_list: list[str] = []
                _emit_progress(
                    progress_callback,
                    walk_forward_id=walk_forward_id,
                    total_windows=len(windows),
                    completed_windows=index,
                    current_window=window,
                    current_parameter_set=selected_parameter_set,
                    stage="completed",
                    recent_error="",
                )
            except Exception as exc:  # noqa: BLE001
                test_run_id = None
                test_metrics = {}
                status = "error"
                message = f"window_{index}: {exc}"
                warnings.append(message)
                window_warning_list = [message]
                _emit_progress(
                    progress_callback,
                    walk_forward_id=walk_forward_id,
                    total_windows=len(windows),
                    completed_windows=index,
                    current_window=window,
                    current_parameter_set=selected_parameter_set,
                    stage="test_failed",
                    recent_error=str(exc),
                )

            window_results.append(
                WalkForwardWindowResult(
                    window_index=index,
                    train_start=window["train_start"].isoformat(),
                    train_end=window["train_end"].isoformat(),
                    test_start=window["test_start"].isoformat(),
                    test_end=window["test_end"].isoformat(),
                    train_batch_id=train_batch_id,
                    train_best_run_id=train_best_run_id,
                    selected_parameter_set=selected_parameter_set,
                    train_metrics=train_metrics,
                    test_run_id=test_run_id,
                    test_metrics=test_metrics,
                    status=status,
                    warnings=window_warning_list,
                )
            )

        window_summary = pd.DataFrame([window.to_row() for window in window_results])
        combined_oos_equity_curve = _combine_segments(combined_segments)
        if combined_oos_equity_curve.empty:
            combined_oos_metrics: dict[str, Any] = {}
        else:
            oos_report = analyze_performance(combined_oos_equity_curve, initial_cash=float(config.get("initial_cash") or 1_000_000.0))
            combined_oos_metrics = dict(oos_report.metrics)
            combined_oos_metrics["run_score"] = calculate_run_score(combined_oos_metrics)
        _emit_progress(
            progress_callback,
            walk_forward_id=walk_forward_id,
            total_windows=len(windows),
            completed_windows=len(windows),
            current_window=None,
            current_parameter_set={},
            stage="finished",
            recent_error="",
        )
        return WalkForwardResult(
            walk_forward_id=walk_forward_id,
            window_summary=window_summary,
            combined_oos_equity_curve=combined_oos_equity_curve,
            combined_oos_metrics=combined_oos_metrics,
            windows=window_results,
            warnings=warnings,
        )


def _combine_segments(segments: list[pd.DataFrame]) -> pd.DataFrame:
    if not segments:
        return pd.DataFrame(columns=["date", "value"])
    combined = pd.concat([frame for frame in segments if not frame.empty], ignore_index=True)
    if combined.empty:
        return pd.DataFrame(columns=["date", "value"])
    combined["date"] = pd.to_datetime(combined["date"], errors="coerce")
    combined["value"] = pd.to_numeric(combined["value"], errors="coerce")
    combined = combined.dropna(subset=["date", "value"]).sort_values("date")
    if combined["date"].duplicated().any():
        combined = combined.drop_duplicates(subset=["date"], keep="first")
    return combined.reset_index(drop=True)


def _oos_segment(equity_curve: pd.DataFrame | pd.Series, starting_capital: float, window_index: int) -> pd.DataFrame:
    if isinstance(equity_curve, pd.Series):
        frame = equity_curve.to_frame(name="value")
        frame["date"] = frame.index
    else:
        frame = equity_curve.copy()
    if frame.empty or not {"date", "value"}.issubset(frame.columns):
        return pd.DataFrame(columns=["date", "value", "walk_forward_window"])
    frame = frame.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce")
    frame["value"] = pd.to_numeric(frame["value"], errors="coerce")
    frame = frame.dropna(subset=["date", "value"]).sort_values("date")
    if frame.empty:
        return pd.DataFrame(columns=["date", "value", "walk_forward_window"])

    returns = frame["value"].pct_change().fillna(0.0)
    capital = float(starting_capital)
    rows: list[dict[str, Any]] = []
    for date_value, daily_return in zip(frame["date"], returns):
        capital *= 1.0 + float(daily_return)
        rows.append(
            {
                "date": pd.Timestamp(date_value),
                "value": float(capital),
                "walk_forward_window": window_index,
            }
        )
    return pd.DataFrame(rows)


def _ok_runs(summary: pd.DataFrame) -> pd.DataFrame:
    if summary.empty or "status" not in summary.columns:
        return pd.DataFrame()
    return summary[summary["status"].astype(str) == "ok"].copy()


def _select_best_row(frame: pd.DataFrame, metric: str) -> pd.Series:
    if frame.empty:
        raise ValueError("无法从空的 train 结果中选择最佳参数。")
    if metric not in frame.columns:
        metric = "run_score"
    values = pd.to_numeric(frame[metric], errors="coerce")
    ranked = frame.assign(_metric=values).dropna(subset=["_metric"])
    if ranked.empty:
        ranked = frame.assign(_metric=0.0)
    ranked = ranked.sort_values(["_metric", "run_id"], ascending=[False, True])
    return ranked.iloc[0].drop(labels=["_metric"])


def _window_metric_columns(prefix: str, metrics: Mapping[str, Any]) -> dict[str, Any]:
    columns = {}
    for key in [
        "total_return",
        "annual_return",
        "max_drawdown",
        "sharpe",
        "sortino",
        "run_score",
    ]:
        columns[f"{prefix}_{key}"] = _number(metrics.get(key))
    return columns


def _row_metrics(row: pd.Series) -> dict[str, Any]:
    return {str(key): _json_safe(value) for key, value in row.to_dict().items()}


def _parameter_set_from_row(row: pd.Series) -> dict[str, Any]:
    value = row.get("parameter_set")
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
        try:
            parsed = ast.literal_eval(value)
            return dict(parsed) if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


def _append_window_suffix(base_title: str, window_index: int, phase: str) -> str:
    title = base_title.strip()
    suffix = f"window {window_index} {phase}"
    return f"{title} | {suffix}" if title else suffix


def _walk_forward_id() -> str:
    return f"{datetime.now():%Y%m%d_%H%M%S_%f}_walk_forward"


def _date(value: date | str | Any) -> date:
    return pd.Timestamp(value).date()


def _number(value: Any) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)


def _text_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    if isinstance(value, (pd.Timestamp,)):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, (dict, list, tuple)):
        return value
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return value
    return value


def _emit_progress(callback: Callable[[dict[str, Any]], None] | None, **payload: Any) -> None:
    if callback is not None:
        callback(payload)
