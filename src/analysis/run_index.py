from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import json
import re

import pandas as pd

from src.analysis.best_run import calculate_run_score
from src.analysis.db import RunsDB, get_runs_db_path
from src.analysis.run_metadata import format_tags, load_run_metadata


RUN_INDEX_COLUMNS = [
    "run_id",
    "created_at",
    "title",
    "notes",
    "tags",
    "favorite",
    "archived",
    "batch_id",
    "parameter_set",
    "strategy_id",
    "start_date",
    "end_date",
    "symbols",
    "data_provider",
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
    "benchmark_type",
    "benchmark_total_return",
    "strategy_excess_return",
    "order_count",
    "rebalance_count",
    "rejected_order_count",
    "partially_filled_order_count",
    "run_score",
    "run_dir",
    "status",
    "metadata_status",
    "warnings",
]


@dataclass(frozen=True)
class RunMetadata:
    run_id: str
    created_at: str | None
    title: str
    notes: str
    tags: str
    favorite: bool
    archived: bool
    batch_id: str | None
    parameter_set: dict[str, Any]
    strategy_id: str
    start_date: str | None
    end_date: str | None
    symbols: str
    data_provider: str
    total_return: float | None
    annual_return: float | None
    max_drawdown: float | None
    max_drawdown_duration_days: int | None
    sharpe: float | None
    sortino: float | None
    omega: float | None
    monthly_win_rate: float | None
    longest_losing_months: int | None
    payoff_ratio: float | None
    profit_factor: float | None
    trade_win_rate: float | None
    benchmark_type: str
    benchmark_total_return: float | None
    strategy_excess_return: float | None
    order_count: int
    rebalance_count: int
    rejected_order_count: int
    partially_filled_order_count: int
    run_score: float | None
    run_dir: str
    status: str
    metadata_status: str
    warnings: list[str] = field(default_factory=list)

    def to_row(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "created_at": self.created_at,
            "title": self.title,
            "notes": self.notes,
            "tags": self.tags,
            "favorite": self.favorite,
            "archived": self.archived,
            "batch_id": self.batch_id,
            "parameter_set": self.parameter_set,
            "strategy_id": self.strategy_id,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "symbols": self.symbols,
            "data_provider": self.data_provider,
            "total_return": self.total_return,
            "annual_return": self.annual_return,
            "max_drawdown": self.max_drawdown,
            "max_drawdown_duration_days": self.max_drawdown_duration_days,
            "sharpe": self.sharpe,
            "sortino": self.sortino,
            "omega": self.omega,
            "monthly_win_rate": self.monthly_win_rate,
            "longest_losing_months": self.longest_losing_months,
            "payoff_ratio": self.payoff_ratio,
            "profit_factor": self.profit_factor,
            "trade_win_rate": self.trade_win_rate,
            "benchmark_type": self.benchmark_type,
            "benchmark_total_return": self.benchmark_total_return,
            "strategy_excess_return": self.strategy_excess_return,
            "order_count": self.order_count,
            "rebalance_count": self.rebalance_count,
            "rejected_order_count": self.rejected_order_count,
            "partially_filled_order_count": self.partially_filled_order_count,
            "run_score": self.run_score,
            "run_dir": self.run_dir,
            "status": self.status,
            "metadata_status": self.metadata_status,
            "warnings": self.warnings,
        }


@dataclass
class RunIndexResult:
    index: pd.DataFrame
    warnings: list[str] = field(default_factory=list)


class RunRepository:
    """Read exported backtest runs using SQLite index with filesystem fallback."""

    def __init__(self, base_dir: Path | str, db_path: Path | str | None = None) -> None:
        self.base_dir = Path(base_dir)
        self.db_path = get_runs_db_path(self.base_dir, db_path=db_path)

    def build_index(self) -> RunIndexResult:
        if not self.base_dir.exists():
            return RunIndexResult(index=pd.DataFrame(columns=RUN_INDEX_COLUMNS), warnings=[])

        try:
            return self._build_index_from_sqlite()
        except Exception as exc:  # noqa: BLE001 - database is an acceleration layer only.
            fallback = self._build_index_from_filesystem()
            fallback.warnings.insert(0, f"sqlite_run_index_failed:{exc}")
            return fallback

    def _build_index_from_sqlite(self) -> RunIndexResult:
        db = RunsDB(self.db_path)
        frame = db.list_runs()
        warnings: list[str] = []
        run_dirs = sorted(path for path in self.base_dir.iterdir() if path.is_dir())
        filesystem_ids = {path.name for path in run_dirs}
        existing_ids = set(frame["run_id"].dropna().astype(str)) if not frame.empty and "run_id" in frame.columns else set()

        for run_dir in [path for path in run_dirs if path.name not in existing_ids]:
            metadata = self._read_run_metadata(run_dir)
            db.upsert_run_record(metadata.to_row())

        frame = db.list_runs()
        if not frame.empty and "run_id" in frame.columns:
            frame = frame[frame["run_id"].astype(str).isin(filesystem_ids)]
        frame = _finalize_index_frame(frame)
        warnings.extend(_warnings_from_frame(frame))
        return RunIndexResult(index=frame, warnings=warnings)

    def _build_index_from_filesystem(self) -> RunIndexResult:
        rows: list[dict[str, Any]] = []
        warnings: list[str] = []
        for run_dir in sorted(path for path in self.base_dir.iterdir() if path.is_dir()):
            metadata = self._read_run_metadata(run_dir)
            rows.append(metadata.to_row())
            warnings.extend(f"{metadata.run_id}: {warning}" for warning in metadata.warnings)

        frame = _finalize_index_frame(pd.DataFrame(rows, columns=RUN_INDEX_COLUMNS))
        return RunIndexResult(index=frame, warnings=warnings)

    def run_dir(self, run_id: str) -> Path:
        return self.base_dir / run_id

    def _read_run_metadata(self, run_dir: Path) -> RunMetadata:
        run_id = run_dir.name
        warnings: list[str] = []
        status = "ok"
        config: dict[str, Any] = {}
        performance: dict[str, Any] = {}
        metadata_bundle = load_run_metadata(run_dir)
        warnings.extend(metadata_bundle.warnings)

        try:
            config = _read_json(run_dir / "config.json")
        except FileNotFoundError:
            warnings.append("missing_config.json")
            status = "incomplete"
        except Exception as exc:  # noqa: BLE001 - one bad run must not break the index.
            return _error_metadata(run_dir, f"invalid_config.json:{exc}")
        warnings.extend(_warnings_from_config(config))

        try:
            performance = _read_json(run_dir / "performance_summary.json")
        except FileNotFoundError:
            warnings.append("missing_performance_summary.json")
            status = _worse_status(status, "incomplete")
        except Exception as exc:  # noqa: BLE001
            return _error_metadata(run_dir, f"invalid_performance_summary.json:{exc}")

        orders, order_warning = _read_csv_optional(run_dir / "orders.csv")
        if order_warning:
            warnings.append(order_warning)
            status = _worse_status(status, "incomplete")

        rebalances, rebalance_warning = _read_csv_optional(run_dir / "rebalances.csv")
        if rebalance_warning:
            warnings.append(rebalance_warning)
            status = _worse_status(status, "incomplete")

        benchmark, benchmark_warning = _read_csv_optional(run_dir / "benchmark.csv")
        benchmark_config = _as_dict(config.get("benchmark"))
        benchmark_enabled = bool(benchmark_config.get("enabled"))
        if benchmark_warning and benchmark_enabled:
            warnings.append(benchmark_warning)
            status = _worse_status(status, "incomplete")
        elif benchmark_warning and not benchmark_enabled:
            warnings.append(benchmark_warning)

        benchmark_total_return, strategy_excess_return = _benchmark_metrics(benchmark)
        score_inputs = {
            "annual_return": _number(performance.get("annual_return")),
            "max_drawdown": _number(performance.get("max_drawdown")),
            "sharpe": _number(performance.get("sharpe")),
        }
        return RunMetadata(
            run_id=run_id,
            created_at=_created_at(run_dir),
            title=metadata_bundle.title,
            notes=metadata_bundle.notes,
            tags=format_tags(metadata_bundle.tags),
            favorite=bool(metadata_bundle.favorite),
            archived=bool(metadata_bundle.archived),
            batch_id=metadata_bundle.batch_id,
            parameter_set=dict(metadata_bundle.parameter_set),
            strategy_id=str(config.get("strategy_id") or _strategy_from_run_id(run_id) or ""),
            start_date=_date_text(config.get("start_date")),
            end_date=_date_text(config.get("end_date")),
            symbols=_symbols_text(config.get("symbols")),
            data_provider=str(config.get("data_provider_id") or config.get("data_provider") or ""),
            total_return=_number(performance.get("total_return")),
            annual_return=_number(performance.get("annual_return")),
            max_drawdown=_number(performance.get("max_drawdown")),
            max_drawdown_duration_days=_int_or_none(performance.get("max_drawdown_duration_days")),
            sharpe=_number(performance.get("sharpe")),
            sortino=_number(performance.get("sortino")),
            omega=_number(performance.get("omega")),
            monthly_win_rate=_number(performance.get("monthly_win_rate")),
            longest_losing_months=_int_or_none(performance.get("longest_losing_months")),
            payoff_ratio=_number(performance.get("payoff_ratio")),
            profit_factor=_number(performance.get("profit_factor")),
            trade_win_rate=_number(performance.get("trade_win_rate")),
            benchmark_type=str(benchmark_config.get("benchmark_type") or "none"),
            benchmark_total_return=benchmark_total_return,
            strategy_excess_return=strategy_excess_return,
            order_count=len(orders),
            rebalance_count=len(rebalances),
            rejected_order_count=_rejected_order_count(orders),
            partially_filled_order_count=_partial_order_count(orders),
            run_score=calculate_run_score(score_inputs),
            run_dir=str(run_dir),
            status=status,
            metadata_status=metadata_bundle.metadata_status,
            warnings=warnings,
        )


def build_run_index(base_dir: Path | str) -> RunIndexResult:
    return RunRepository(base_dir).build_index()


def build_run_metadata_from_dir(run_dir: Path | str) -> RunMetadata:
    run_dir = Path(run_dir)
    return RunRepository(run_dir.parent)._read_run_metadata(run_dir)


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    return payload if isinstance(payload, dict) else {}


def _read_csv_optional(path: Path) -> tuple[pd.DataFrame, str | None]:
    if not path.exists():
        return pd.DataFrame(), f"missing_{path.name}"
    try:
        return pd.read_csv(path), None
    except pd.errors.EmptyDataError:
        return pd.DataFrame(), None
    except Exception as exc:  # noqa: BLE001
        return pd.DataFrame(), f"invalid_{path.name}:{exc}"


def _error_metadata(run_dir: Path, warning: str) -> RunMetadata:
    run_id = run_dir.name
    metadata_bundle = load_run_metadata(run_dir)
    warnings = [warning, *metadata_bundle.warnings]
    return RunMetadata(
        run_id=run_id,
        created_at=_created_at(run_dir),
        title=metadata_bundle.title,
        notes=metadata_bundle.notes,
        tags=format_tags(metadata_bundle.tags),
        favorite=bool(metadata_bundle.favorite),
        archived=bool(metadata_bundle.archived),
        batch_id=metadata_bundle.batch_id,
        parameter_set=dict(metadata_bundle.parameter_set),
        strategy_id=_strategy_from_run_id(run_id) or "",
        start_date=None,
        end_date=None,
        symbols="",
        data_provider="",
        total_return=None,
        annual_return=None,
        max_drawdown=None,
        max_drawdown_duration_days=None,
        sharpe=None,
        sortino=None,
        omega=None,
        monthly_win_rate=None,
        longest_losing_months=None,
        payoff_ratio=None,
        profit_factor=None,
        trade_win_rate=None,
        benchmark_type="none",
        benchmark_total_return=None,
        strategy_excess_return=None,
        order_count=0,
        rebalance_count=0,
        rejected_order_count=0,
        partially_filled_order_count=0,
        run_score=None,
        run_dir=str(run_dir),
        status="error",
        metadata_status=metadata_bundle.metadata_status,
        warnings=warnings,
    )


def _created_at(run_dir: Path) -> str | None:
    match = re.match(r"(\d{8}_\d{6})", run_dir.name)
    if match:
        try:
            return datetime.strptime(match.group(1), "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    try:
        return datetime.fromtimestamp(run_dir.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")
    except OSError:
        return None


def _strategy_from_run_id(run_id: str) -> str | None:
    match = re.match(r"\d{8}_\d{6}(?:_\d{6})?_(.+)", run_id)
    return match.group(1) if match else None


def _worse_status(current: str, candidate: str) -> str:
    rank = {"ok": 0, "incomplete": 1, "error": 2}
    return candidate if rank[candidate] > rank[current] else current


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _symbols_text(value: Any) -> str:
    if isinstance(value, list):
        return ",".join(str(item) for item in value)
    if isinstance(value, tuple):
        return ",".join(str(item) for item in value)
    return str(value or "")


def _date_text(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    return str(value)


def _number(value: Any) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)


def _int_or_none(value: Any) -> int | None:
    numeric = _number(value)
    if numeric is None:
        return None
    return int(numeric)


def _benchmark_metrics(frame: pd.DataFrame) -> tuple[float | None, float | None]:
    if frame.empty:
        return None, None
    last = frame.iloc[-1]
    benchmark_total_return = _number(last.get("benchmark_return"))
    strategy_excess_return = _number(last.get("excess_return"))
    return benchmark_total_return, strategy_excess_return


def _rejected_order_count(orders: pd.DataFrame) -> int:
    if orders.empty:
        return 0
    rejected = pd.Series(False, index=orders.index)
    if "status" in orders.columns:
        rejected = rejected | orders["status"].astype(str).str.lower().isin({"rejected", "canceled", "cancelled", "margin"})
    if "reject_reason" in orders.columns:
        rejected = rejected | orders["reject_reason"].notna() & (orders["reject_reason"].astype(str) != "")
    return int(rejected.sum())


def _partial_order_count(orders: pd.DataFrame) -> int:
    if orders.empty:
        return 0
    partial = pd.Series(False, index=orders.index)
    if "constraint_status" in orders.columns:
        partial = partial | (orders["constraint_status"].astype(str) == "partially_filled")
    if "status" in orders.columns:
        partial = partial | (orders["status"].astype(str).str.lower() == "partially_filled")
    return int(partial.sum())


def _finalize_index_frame(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy() if isinstance(frame, pd.DataFrame) else pd.DataFrame()
    if result.empty:
        return pd.DataFrame(columns=RUN_INDEX_COLUMNS)
    result = result.reindex(columns=RUN_INDEX_COLUMNS)
    return result.sort_values(["created_at", "run_id"], ascending=[False, False], na_position="last").reset_index(drop=True)


def _warnings_from_frame(frame: pd.DataFrame) -> list[str]:
    if frame.empty or "run_id" not in frame.columns or "warnings" not in frame.columns:
        return []
    warnings: list[str] = []
    for _, row in frame.iterrows():
        row_warnings = row.get("warnings")
        if isinstance(row_warnings, list):
            warnings.extend(f"{row.get('run_id')}: {warning}" for warning in row_warnings)
    return warnings


def _warnings_from_config(config: dict[str, Any]) -> list[str]:
    warnings: list[str] = []
    for key in ("universe_warnings", "corporate_action_warnings"):
        value = config.get(key)
        if isinstance(value, list):
            warnings.extend(str(item) for item in value if str(item).strip())
        elif isinstance(value, tuple):
            warnings.extend(str(item) for item in value if str(item).strip())
        elif isinstance(value, str) and value.strip():
            warnings.append(value.strip())
    return warnings
