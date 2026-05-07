from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import json
import pandas as pd

from src.analysis.db import RunsDB, get_runs_db_path
from src.analysis.experiment_comparison import (
    build_parameter_effect_summary,
    load_batch_summary,
    parse_parameter_set,
)
from src.analysis.multiple_testing import build_multiple_testing_frame, deflated_sharpe_ratio
from src.analysis.overfitting import OverfitDetector
from src.analysis.run_index import RunRepository
from src.config import BATCHES_DIR, RUNS_DIR


@dataclass
class BatchReport:
    batch_id: str
    metadata: dict[str, Any]
    parameter_grid_summary: dict[str, Any]
    result_summary: dict[str, Any]
    parameter_effects: dict[str, pd.DataFrame]
    risk_execution_summary: dict[str, Any]
    statistical_credibility: dict[str, Any]
    key_findings: list[str]
    warnings: list[str] = field(default_factory=list)
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "metadata": self.metadata,
            "parameter_grid_summary": self.parameter_grid_summary,
            "result_summary": self.result_summary,
            "parameter_effects": {name: frame.to_dict(orient="records") for name, frame in self.parameter_effects.items()},
            "risk_execution_summary": self.risk_execution_summary,
            "statistical_credibility": self.statistical_credibility,
            "key_findings": self.key_findings,
            "warnings": self.warnings,
            "tables": {name: frame.to_dict(orient="records") for name, frame in self.tables.items()},
        }


class BatchReportBuilder:
    def __init__(self, *, batches_dir: Path | str = BATCHES_DIR, runs_dir: Path | str = RUNS_DIR) -> None:
        self.batches_dir = Path(batches_dir)
        self.runs_dir = Path(runs_dir)

    def build(self, batch_id: str) -> BatchReport:
        warnings: list[str] = []
        batch_dir = self.batches_dir / str(batch_id)
        metadata = _read_metadata(batch_dir / "batch_metadata.json", batch_id, warnings)
        try:
            batch_summary = load_batch_summary(batch_id, self.batches_dir)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"missing_or_invalid_batch_summary.csv:{exc}")
            batch_summary = pd.DataFrame()

        run_index = RunRepository(self.runs_dir).build_index().index
        merged = _merge_run_index(batch_summary, run_index)
        multiple_testing = build_multiple_testing_frame(merged, sharpe_column="sharpe")
        if not multiple_testing.empty:
            merged = multiple_testing
        parameter_grid_summary = _parameter_grid_summary(metadata, batch_summary)
        result_summary = _result_summary(merged)
        parameter_effects = _parameter_effects(merged, metadata)
        risk_execution = _risk_execution_summary(merged)
        statistical_credibility, multiple_testing_table = _statistical_credibility_summary(merged)
        key_findings = _key_findings(
            metadata=metadata,
            result_summary=result_summary,
            parameter_effects=parameter_effects,
            risk_execution_summary=risk_execution,
            statistical_credibility=statistical_credibility,
            warnings=warnings,
        )
        return BatchReport(
            batch_id=str(batch_id),
            metadata=metadata,
            parameter_grid_summary=parameter_grid_summary,
            result_summary=result_summary,
            parameter_effects=parameter_effects,
            risk_execution_summary=risk_execution,
            statistical_credibility=statistical_credibility,
            key_findings=key_findings,
            warnings=warnings,
            tables={"batch_summary": batch_summary, "experiment_summary": merged, "multiple_testing": multiple_testing_table},
        )


def build_batch_report(
    batch_id: str,
    *,
    batches_dir: Path | str = BATCHES_DIR,
    runs_dir: Path | str = RUNS_DIR,
) -> BatchReport:
    return BatchReportBuilder(batches_dir=batches_dir, runs_dir=runs_dir).build(batch_id)


def build_batch_index(batches_dir: Path | str = BATCHES_DIR) -> pd.DataFrame:
    directory = Path(batches_dir)
    columns = [
        "batch_id",
        "title",
        "status",
        "total_runs",
        "succeeded_runs",
        "failed_runs",
        "created_at",
        "completed_at",
        "best_run_id",
        "tags",
        "warnings",
    ]
    if not directory.exists():
        return pd.DataFrame(columns=columns)
    try:
        db = RunsDB(get_runs_db_path(directory))
        frame = db.list_batches()
        batch_dirs = sorted([path for path in directory.iterdir() if path.is_dir()], reverse=True)
        filesystem_ids = {path.name for path in batch_dirs}
        existing_ids = set(frame["batch_id"].dropna().astype(str)) if not frame.empty and "batch_id" in frame.columns else set()
        for batch_dir in [path for path in batch_dirs if path.name not in existing_ids]:
            warnings: list[str] = []
            metadata = _read_metadata(batch_dir / "batch_metadata.json", batch_dir.name, warnings)
            db.upsert_batch_record(_batch_index_row(metadata, batch_dir.name, warnings))
        frame = db.list_batches()
        if not frame.empty and "batch_id" in frame.columns:
            frame = frame[frame["batch_id"].astype(str).isin(filesystem_ids)]
        return frame.reindex(columns=columns)
    except Exception:
        return _build_batch_index_from_files(directory, columns)


def _build_batch_index_from_files(directory: Path, columns: list[str]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for batch_dir in sorted([path for path in directory.iterdir() if path.is_dir()], reverse=True):
        warnings: list[str] = []
        metadata = _read_metadata(batch_dir / "batch_metadata.json", batch_dir.name, warnings)
        rows.append(_batch_index_row(metadata, batch_dir.name, warnings))
    return pd.DataFrame(rows, columns=columns)


def _batch_index_row(metadata: dict[str, Any], batch_id: str, warnings: list[str]) -> dict[str, Any]:
    return {
        "batch_id": metadata.get("batch_id") or batch_id,
        "title": metadata.get("title", ""),
        "status": metadata.get("status", "unknown"),
        "total_runs": metadata.get("total_runs"),
        "succeeded_runs": metadata.get("succeeded_runs"),
        "failed_runs": metadata.get("failed_runs"),
        "created_at": metadata.get("created_at"),
        "completed_at": metadata.get("completed_at"),
        "best_run_id": metadata.get("best_run_id"),
        "best_metric": metadata.get("best_metric"),
        "tags": ", ".join(str(tag) for tag in metadata.get("tags", []) or []),
        "notes": metadata.get("notes", ""),
        "parameter_grid": metadata.get("parameter_grid", {}),
        "base_config_summary": metadata.get("base_config_summary", {}),
        "warnings": warnings or metadata.get("warnings", []),
    }


def export_batch_report_markdown(report: BatchReport, path: Path | str | None = None) -> str:
    lines = [
        f"# Batch Report: {report.metadata.get('title') or report.batch_id}",
        "",
        "## Batch 基本信息",
        _markdown_dict(report.metadata),
        "",
        "## 参数网格摘要",
        _markdown_dict(report.parameter_grid_summary),
        "",
        "## 结果摘要",
        _markdown_dict(report.result_summary),
        "",
        "## 参数效果摘要",
        _markdown_parameter_effects(report.parameter_effects),
        "",
        "## 风险和执行摘要",
        _markdown_dict(report.risk_execution_summary),
        "",
        "## 统计可信度",
        _markdown_dict(report.statistical_credibility),
        "",
        "## 多重检验结果",
        _markdown_dataframe(report.tables.get("multiple_testing", pd.DataFrame())),
        "",
        "## Key Findings",
        _markdown_list(report.key_findings),
        "",
        "## Warnings",
        _markdown_list(report.warnings or ["无"]),
        "",
    ]
    markdown = "\n".join(lines)
    if path is not None:
        Path(path).write_text(markdown, encoding="utf-8")
    return markdown


def _read_metadata(path: Path, batch_id: str, warnings: list[str]) -> dict[str, Any]:
    if not path.exists():
        warnings.append("missing_batch_metadata.json")
        return {
            "batch_id": str(batch_id),
            "title": "",
            "notes": "",
            "tags": [],
            "status": "unknown",
            "total_runs": None,
            "succeeded_runs": None,
            "failed_runs": None,
            "parameter_grid": {},
        }
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"invalid_batch_metadata.json:{exc}")
        return {"batch_id": str(batch_id), "status": "unknown", "parameter_grid": {}}
    return payload if isinstance(payload, dict) else {"batch_id": str(batch_id), "status": "unknown", "parameter_grid": {}}


def _merge_run_index(batch_summary: pd.DataFrame, run_index: pd.DataFrame) -> pd.DataFrame:
    if batch_summary.empty or run_index.empty or "run_id" not in batch_summary.columns:
        return batch_summary.copy()
    index_columns = [
        column
        for column in [
            "run_id",
            "strategy_id",
            "order_count",
            "rejected_order_count",
            "partially_filled_order_count",
            "strategy_excess_return",
        ]
        if column in run_index.columns
    ]
    if "run_id" not in index_columns:
        return batch_summary.copy()
    return batch_summary.merge(run_index[index_columns], on="run_id", how="left")


def _parameter_grid_summary(metadata: dict[str, Any], batch_summary: pd.DataFrame) -> dict[str, Any]:
    grid = metadata.get("parameter_grid") if isinstance(metadata.get("parameter_grid"), dict) else {}
    parameter_counts = {str(key): len(value) if isinstance(value, list) else 0 for key, value in grid.items()}
    total = 1
    for count in parameter_counts.values():
        total *= count
    if not parameter_counts and not batch_summary.empty and "parameter_set" in batch_summary.columns:
        keys: dict[str, set[Any]] = {}
        for value in batch_summary["parameter_set"]:
            parsed = parse_parameter_set(value)
            for key, item in parsed.items():
                keys.setdefault(str(key), set()).add(str(item))
        parameter_counts = {key: len(items) for key, items in keys.items()}
        total = len(batch_summary)
    return {
        "parameter_grid": grid,
        "parameter_counts": parameter_counts,
        "total_combinations": int(total) if parameter_counts else int(len(batch_summary)),
    }


def _result_summary(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {"available": False}
    success = frame[frame.get("status", pd.Series(dtype=str)).astype(str) == "ok"].copy()
    failed = frame[frame.get("status", pd.Series(dtype=str)).astype(str) == "error"].copy()
    return {
        "available": True,
        "best_run_by_run_score": _best_row(success, "run_score"),
        "best_run_by_total_return": _best_row(success, "total_return"),
        "best_run_by_sharpe": _best_row(success, "sharpe"),
        "best_run_by_max_drawdown": _best_row(success, "max_drawdown"),
        "failed_runs": failed[["parameter_set", "error"]].to_dict(orient="records") if {"parameter_set", "error"}.issubset(failed.columns) else [],
    }


def _parameter_effects(frame: pd.DataFrame, metadata: dict[str, Any]) -> dict[str, pd.DataFrame]:
    grid = metadata.get("parameter_grid") if isinstance(metadata.get("parameter_grid"), dict) else {}
    effects: dict[str, pd.DataFrame] = {}
    for parameter in grid.keys():
        effect = build_parameter_effect_summary(frame, str(parameter))
        if not effect.empty:
            effects[str(parameter)] = effect
    return effects


def _risk_execution_summary(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {"available": False}
    order_count = _sum_column(frame, "order_count")
    rejected = _sum_column(frame, "rejected_order_count")
    partial = _sum_column(frame, "partially_filled_order_count")
    return {
        "available": True,
        "total_order_count": order_count,
        "total_rejected_order_count": rejected,
        "total_partially_filled_order_count": partial,
        "runs_with_most_rejections": _top_runs(frame, "rejected_order_count"),
        "runs_with_largest_drawdown": _top_runs(frame, "max_drawdown", ascending=True),
        "worst_total_return_runs": _top_runs(frame, "total_return", ascending=True),
    }


def _key_findings(
    *,
    metadata: dict[str, Any],
    result_summary: dict[str, Any],
    parameter_effects: dict[str, pd.DataFrame],
    risk_execution_summary: dict[str, Any],
    statistical_credibility: dict[str, Any],
    warnings: list[str],
) -> list[str]:
    total = metadata.get("total_runs")
    succeeded = metadata.get("succeeded_runs")
    failed = metadata.get("failed_runs")
    findings = [f"本批次共 {total} 个 run，{succeeded} 个成功，{failed} 个失败。"]
    best = result_summary.get("best_run_by_run_score") or {}
    if best.get("run_id"):
        findings.append(f"最高 run_score 来自 {best['run_id']}，参数为 {best.get('parameter_set')}。")
    if int(failed or 0):
        findings.append(f"有 {failed} 个 run 失败，错误已记录在 batch_summary.csv。")
    rejected = int(risk_execution_summary.get("total_rejected_order_count") or 0)
    if rejected:
        findings.append(f"本批次累计 {rejected} 笔拒单，建议检查市场约束设置。")
    for parameter, frame in parameter_effects.items():
        if "run_score" in frame.columns and not frame.empty:
            best_idx = pd.to_numeric(frame["run_score"], errors="coerce").idxmax()
            if pd.notna(best_idx):
                findings.append(f"{parameter}={frame.loc[best_idx, parameter]} 的平均 run_score 最高。")
    if statistical_credibility.get("available"):
        findings.append(
            "多重检验校正后仍显著的 run 数量为 "
            f"{statistical_credibility.get('significant_bonferroni_count', 0)}（Bonferroni）/ "
            f"{statistical_credibility.get('significant_fdr_count', 0)}（FDR）。"
        )
        findings.append(f"过拟合风险等级为 {statistical_credibility.get('overfit_risk_level', 'unknown')}。")
    if warnings:
        findings.append(f"报告构建记录了 {len(warnings)} 条 warning。")
    return findings


def _statistical_credibility_summary(frame: pd.DataFrame) -> tuple[dict[str, Any], pd.DataFrame]:
    if frame.empty:
        return {"available": False, "message": "缺少可用于统计可信度分析的 batch 数据。"}, pd.DataFrame()

    multiple_testing = build_multiple_testing_frame(frame, sharpe_column="sharpe")
    trial_count = int(len(frame))
    sharpe_series = pd.to_numeric(frame.get("sharpe", pd.Series(dtype=float)), errors="coerce").dropna()
    best_sharpe = float(sharpe_series.max()) if not sharpe_series.empty else None
    dsr = deflated_sharpe_ratio(best_sharpe, trial_count) if best_sharpe is not None else None
    detector = OverfitDetector()
    overfit = detector.detect(batch_summary=frame, metric="run_score", deflated_sharpe=dsr, num_trials=trial_count)

    summary = {
        "available": True,
        "num_trials": trial_count,
        "significant_bonferroni_count": int(multiple_testing.get("bonferroni_significant", pd.Series(dtype=bool)).fillna(False).sum()) if not multiple_testing.empty else 0,
        "significant_fdr_count": int(multiple_testing.get("fdr_significant", pd.Series(dtype=bool)).fillna(False).sum()) if not multiple_testing.empty else 0,
        "best_sharpe": best_sharpe,
        "deflated_sharpe_ratio": dsr,
        "overfit_risk_level": overfit.risk_level,
        "overfit_reasons": overfit.reasons,
    }
    return summary, multiple_testing


def _best_row(frame: pd.DataFrame, metric: str) -> dict[str, Any]:
    if frame.empty or metric not in frame.columns:
        return {}
    values = pd.to_numeric(frame[metric], errors="coerce")
    rows = frame.assign(_metric=values).dropna(subset=["_metric"])
    if rows.empty:
        return {}
    ascending = False
    row = rows.sort_values("_metric", ascending=ascending).iloc[0].drop(labels=["_metric"]).to_dict()
    return row


def _sum_column(frame: pd.DataFrame, column: str) -> int:
    if column not in frame.columns:
        return 0
    return int(pd.to_numeric(frame[column], errors="coerce").fillna(0).sum())


def _top_runs(frame: pd.DataFrame, column: str, *, ascending: bool = False) -> list[dict[str, Any]]:
    if column not in frame.columns or "run_id" not in frame.columns:
        return []
    rows = frame.copy()
    rows[column] = pd.to_numeric(rows[column], errors="coerce")
    rows = rows.dropna(subset=[column]).sort_values(column, ascending=ascending).head(5)
    return rows[["run_id", column, "parameter_set"]].to_dict(orient="records") if "parameter_set" in rows.columns else rows[["run_id", column]].to_dict(orient="records")


def _markdown_parameter_effects(effects: dict[str, pd.DataFrame]) -> str:
    if not effects:
        return "无数据"
    lines: list[str] = []
    for parameter, frame in effects.items():
        lines.append(f"### {parameter}")
        lines.append("```csv")
        lines.append(frame.to_csv(index=False).strip())
        lines.append("```")
        lines.append("")
    return "\n".join(lines)


def _markdown_dict(payload: dict[str, Any]) -> str:
    if not payload:
        return "无数据"
    return "\n".join(f"- `{key}`: {_serialize_markdown(value)}" for key, value in payload.items())


def _markdown_dataframe(frame: pd.DataFrame) -> str:
    if frame.empty:
        return "无数据"
    return "\n".join(["```csv", frame.to_csv(index=False).strip(), "```"])


def _markdown_list(values: list[str]) -> str:
    return "\n".join(f"- {value}" for value in values) if values else "- 无"


def _serialize_markdown(value: Any) -> str:
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)
