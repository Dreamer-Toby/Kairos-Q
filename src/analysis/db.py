from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Mapping
import json
import sqlite3

import pandas as pd

from src.config import RESULTS_DIR


RUNS_DB_FILENAME = "runs.sqlite"
RUNS_DB_PATH = RESULTS_DIR / RUNS_DB_FILENAME

RUNS_TABLE_COLUMNS = [
    "run_id",
    "created_at",
    "strategy_id",
    "symbols",
    "start_date",
    "end_date",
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
    "title",
    "notes",
    "tags",
    "favorite",
    "archived",
    "batch_id",
    "parameter_set",
    "status",
    "metadata_status",
    "run_dir",
    "warnings",
    "updated_at",
]

BATCHES_TABLE_COLUMNS = [
    "batch_id",
    "title",
    "status",
    "total_runs",
    "succeeded_runs",
    "failed_runs",
    "created_at",
    "completed_at",
    "best_run_id",
    "best_metric",
    "tags",
    "notes",
    "parameter_grid",
    "base_config_summary",
    "warnings",
    "updated_at",
]

RUNS_JSON_FIELDS = {"parameter_set", "warnings"}
BATCHES_JSON_FIELDS = {"parameter_grid", "base_config_summary", "warnings"}


@dataclass(frozen=True)
class SQLiteRecord:
    payload: dict[str, Any]
    status: str = "ok"


class RunsDBError(RuntimeError):
    """Raised when the local SQLite metadata store cannot be accessed."""


class RunsDB:
    """SQLite-backed run and batch metadata store."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = get_runs_db_path(db_path=db_path)

    def ensure_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._raw_connect() as con:
            con.execute("PRAGMA foreign_keys = ON")
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    created_at TEXT,
                    strategy_id TEXT,
                    symbols TEXT,
                    start_date TEXT,
                    end_date TEXT,
                    data_provider TEXT,
                    total_return REAL,
                    annual_return REAL,
                    max_drawdown REAL,
                    max_drawdown_duration_days INTEGER,
                    sharpe REAL,
                    sortino REAL,
                    omega REAL,
                    monthly_win_rate REAL,
                    longest_losing_months INTEGER,
                    payoff_ratio REAL,
                    profit_factor REAL,
                    trade_win_rate REAL,
                    benchmark_type TEXT,
                    benchmark_total_return REAL,
                    strategy_excess_return REAL,
                    order_count INTEGER,
                    rebalance_count INTEGER,
                    rejected_order_count INTEGER,
                    partially_filled_order_count INTEGER,
                    run_score REAL,
                    title TEXT,
                    notes TEXT,
                    tags TEXT,
                    favorite INTEGER,
                    archived INTEGER,
                    batch_id TEXT,
                    parameter_set TEXT,
                    status TEXT,
                    metadata_status TEXT,
                    run_dir TEXT,
                    warnings TEXT,
                    updated_at TEXT
                )
                """
            )
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS batches (
                    batch_id TEXT PRIMARY KEY,
                    title TEXT,
                    status TEXT,
                    total_runs INTEGER,
                    succeeded_runs INTEGER,
                    failed_runs INTEGER,
                    created_at TEXT,
                    completed_at TEXT,
                    best_run_id TEXT,
                    best_metric TEXT,
                    tags TEXT,
                    notes TEXT,
                    parameter_grid TEXT,
                    base_config_summary TEXT,
                    warnings TEXT,
                    updated_at TEXT
                )
                """
            )
            self._ensure_columns(con, "runs", RUNS_TABLE_COLUMNS)
            self._ensure_columns(con, "batches", BATCHES_TABLE_COLUMNS)
            con.execute("CREATE INDEX IF NOT EXISTS idx_runs_created_at ON runs(created_at)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_runs_strategy_id ON runs(strategy_id)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_runs_batch_id ON runs(batch_id)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_batches_created_at ON batches(created_at)")

    def list_runs(self) -> pd.DataFrame:
        try:
            with self._connect() as con:
                frame = pd.read_sql_query(
                    f"SELECT {', '.join(RUNS_TABLE_COLUMNS)} FROM runs ORDER BY created_at DESC, run_id DESC",
                    con,
                )
        except Exception as exc:  # noqa: BLE001
            raise RunsDBError(f"读取 runs 索引失败: {exc}") from exc
        return _parse_runs_frame(frame)

    def list_batches(self) -> pd.DataFrame:
        try:
            with self._connect() as con:
                frame = pd.read_sql_query(
                    f"SELECT {', '.join(BATCHES_TABLE_COLUMNS)} FROM batches ORDER BY created_at DESC, batch_id DESC",
                    con,
                )
        except Exception as exc:  # noqa: BLE001
            raise RunsDBError(f"读取 batches 索引失败: {exc}") from exc
        return _parse_batches_frame(frame)

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        frame = self._select_frame("runs", RUNS_TABLE_COLUMNS, "run_id", run_id)
        if frame.empty:
            return None
        return _parse_runs_frame(frame).iloc[0].to_dict()

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        frame = self._select_frame("batches", BATCHES_TABLE_COLUMNS, "batch_id", batch_id)
        if frame.empty:
            return None
        return _parse_batches_frame(frame).iloc[0].to_dict()

    def upsert_run_record(self, row: Mapping[str, Any], *, merge_existing: bool = True) -> dict[str, Any]:
        cleaned = self._clean_record(row)
        run_id = str(cleaned.get("run_id") or "").strip()
        if not run_id:
            raise RunsDBError("run_id 不能为空")
        if merge_existing:
            existing = self.get_run(run_id)
            if existing:
                cleaned = _merge_record(existing, cleaned, RUNS_TABLE_COLUMNS)
        payload = self._normalize_run_payload(cleaned)
        self._write_row("runs", RUNS_TABLE_COLUMNS, payload, conflict_key="run_id")
        return payload

    def upsert_batch_record(self, row: Mapping[str, Any], *, merge_existing: bool = True) -> dict[str, Any]:
        cleaned = self._clean_record(row)
        batch_id = str(cleaned.get("batch_id") or "").strip()
        if not batch_id:
            raise RunsDBError("batch_id 不能为空")
        if merge_existing:
            existing = self.get_batch(batch_id)
            if existing:
                cleaned = _merge_record(existing, cleaned, BATCHES_TABLE_COLUMNS)
        payload = self._normalize_batch_payload(cleaned)
        self._write_row("batches", BATCHES_TABLE_COLUMNS, payload, conflict_key="batch_id")
        return payload

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.ensure_schema()
        with self._raw_connect() as con:
            yield con

    @contextmanager
    def _raw_connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(str(self.db_path))
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        finally:
            con.close()

    def _ensure_columns(self, con: sqlite3.Connection, table: str, columns: list[str]) -> None:
        existing = {
            str(row["name"])
            for row in con.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for column in columns:
            if column not in existing:
                sql_type = "INTEGER" if column in {"favorite", "archived", "order_count", "rebalance_count", "rejected_order_count", "partially_filled_order_count", "max_drawdown_duration_days", "longest_losing_months", "total_runs", "succeeded_runs", "failed_runs"} else "TEXT"
                if column in {"total_return", "annual_return", "max_drawdown", "sharpe", "sortino", "omega", "monthly_win_rate", "payoff_ratio", "profit_factor", "trade_win_rate", "benchmark_total_return", "strategy_excess_return", "run_score"}:
                    sql_type = "REAL"
                if column in {"created_at", "updated_at", "status", "title", "notes", "tags", "batch_id", "parameter_set", "metadata_status", "run_dir", "symbols", "start_date", "end_date", "data_provider", "benchmark_type", "best_run_id", "best_metric", "warnings"}:
                    sql_type = "TEXT"
                if column in {"parameter_grid", "base_config_summary"}:
                    sql_type = "TEXT"
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")

    def _select_frame(self, table: str, columns: list[str], key: str, value: str) -> pd.DataFrame:
        try:
            with self._connect() as con:
                return pd.read_sql_query(
                    f"SELECT {', '.join(columns)} FROM {table} WHERE {key} = ?",
                    con,
                    params=[str(value)],
                )
        except Exception as exc:  # noqa: BLE001
            raise RunsDBError(f"读取 {table} 记录失败: {exc}") from exc

    def _write_row(self, table: str, columns: list[str], payload: dict[str, Any], *, conflict_key: str) -> None:
        insert_columns = ", ".join(columns)
        placeholders = ", ".join(["?"] * len(columns))
        updates = ", ".join(f"{column}=excluded.{column}" for column in columns if column != conflict_key)
        values = [payload.get(column) for column in columns]
        with self._connect() as con:
            con.execute(
                f"""
                INSERT INTO {table} ({insert_columns})
                VALUES ({placeholders})
                ON CONFLICT({conflict_key}) DO UPDATE SET {updates}
                """,
                values,
            )

    def _clean_record(self, row: Mapping[str, Any]) -> dict[str, Any]:
        return {str(key): _clean_value(value) for key, value in row.items()}

    def _normalize_run_payload(self, row: Mapping[str, Any]) -> dict[str, Any]:
        payload = _default_run_payload()
        payload.update({key: row.get(key, payload.get(key)) for key in payload})
        payload["run_id"] = str(row.get("run_id") or payload["run_id"])
        payload["created_at"] = _text_or_none(row.get("created_at")) or payload["created_at"]
        payload["strategy_id"] = _text_or_empty(row.get("strategy_id"))
        payload["symbols"] = _text_or_empty(row.get("symbols"))
        payload["start_date"] = _text_or_none(row.get("start_date"))
        payload["end_date"] = _text_or_none(row.get("end_date"))
        payload["data_provider"] = _text_or_empty(row.get("data_provider"))
        payload["total_return"] = _number_or_none(row.get("total_return"))
        payload["annual_return"] = _number_or_none(row.get("annual_return"))
        payload["max_drawdown"] = _number_or_none(row.get("max_drawdown"))
        payload["max_drawdown_duration_days"] = _int_or_none(row.get("max_drawdown_duration_days"))
        payload["sharpe"] = _number_or_none(row.get("sharpe"))
        payload["sortino"] = _number_or_none(row.get("sortino"))
        payload["omega"] = _number_or_none(row.get("omega"))
        payload["monthly_win_rate"] = _number_or_none(row.get("monthly_win_rate"))
        payload["longest_losing_months"] = _int_or_none(row.get("longest_losing_months"))
        payload["payoff_ratio"] = _number_or_none(row.get("payoff_ratio"))
        payload["profit_factor"] = _number_or_none(row.get("profit_factor"))
        payload["trade_win_rate"] = _number_or_none(row.get("trade_win_rate"))
        payload["benchmark_type"] = _text_or_empty(row.get("benchmark_type")) or "none"
        payload["benchmark_total_return"] = _number_or_none(row.get("benchmark_total_return"))
        payload["strategy_excess_return"] = _number_or_none(row.get("strategy_excess_return"))
        payload["order_count"] = _int_or_none(row.get("order_count"))
        payload["rebalance_count"] = _int_or_none(row.get("rebalance_count"))
        payload["rejected_order_count"] = _int_or_none(row.get("rejected_order_count"))
        payload["partially_filled_order_count"] = _int_or_none(row.get("partially_filled_order_count"))
        payload["run_score"] = _number_or_none(row.get("run_score"))
        payload["title"] = _text_or_empty(row.get("title"))
        payload["notes"] = _text_or_empty(row.get("notes"))
        payload["tags"] = _format_tags_value(row.get("tags"))
        payload["favorite"] = bool(row.get("favorite", False))
        payload["archived"] = bool(row.get("archived", False))
        payload["batch_id"] = _text_or_none(row.get("batch_id"))
        payload["parameter_set"] = _json_text(row.get("parameter_set"), default={})
        payload["status"] = _text_or_empty(row.get("status")) or "ok"
        payload["metadata_status"] = _text_or_empty(row.get("metadata_status")) or "missing"
        payload["run_dir"] = _text_or_empty(row.get("run_dir"))
        payload["warnings"] = _json_text(row.get("warnings"), default=[])
        payload["updated_at"] = _text_or_none(row.get("updated_at"))
        return payload

    def _normalize_batch_payload(self, row: Mapping[str, Any]) -> dict[str, Any]:
        payload = _default_batch_payload()
        payload.update({key: row.get(key, payload.get(key)) for key in payload})
        payload["batch_id"] = str(row.get("batch_id") or payload["batch_id"])
        payload["title"] = _text_or_empty(row.get("title"))
        payload["status"] = _text_or_empty(row.get("status")) or "unknown"
        payload["total_runs"] = _int_or_none(row.get("total_runs"))
        payload["succeeded_runs"] = _int_or_none(row.get("succeeded_runs"))
        payload["failed_runs"] = _int_or_none(row.get("failed_runs"))
        payload["created_at"] = _text_or_none(row.get("created_at"))
        payload["completed_at"] = _text_or_none(row.get("completed_at"))
        payload["best_run_id"] = _text_or_none(row.get("best_run_id"))
        payload["best_metric"] = _text_or_none(row.get("best_metric"))
        payload["tags"] = _format_tags_value(row.get("tags"))
        payload["notes"] = _text_or_empty(row.get("notes"))
        payload["parameter_grid"] = _json_text(row.get("parameter_grid"), default={})
        payload["base_config_summary"] = _json_text(row.get("base_config_summary"), default={})
        payload["warnings"] = _json_text(row.get("warnings"), default=[])
        payload["updated_at"] = _text_or_none(row.get("updated_at"))
        return payload


def get_runs_db_path(base_dir: Path | str | None = None, *, db_path: Path | str | None = None) -> Path:
    if db_path is not None:
        return Path(db_path)
    if base_dir is None:
        return RUNS_DB_PATH
    base = Path(base_dir)
    if base.name in {"runs", "batches"}:
        return base.parent / RUNS_DB_FILENAME
    return base / RUNS_DB_FILENAME


def ensure_runs_db(db_path: Path | str | None = None) -> Path:
    db = RunsDB(db_path)
    db.ensure_schema()
    return db.db_path


def load_run_record(run_id: str, *, db_path: Path | str | None = None) -> dict[str, Any] | None:
    return RunsDB(db_path).get_run(run_id)


def load_batch_record(batch_id: str, *, db_path: Path | str | None = None) -> dict[str, Any] | None:
    return RunsDB(db_path).get_batch(batch_id)


def load_runs_frame(db_path: Path | str | None = None) -> pd.DataFrame:
    return RunsDB(db_path).list_runs()


def load_batches_frame(db_path: Path | str | None = None) -> pd.DataFrame:
    return RunsDB(db_path).list_batches()


def upsert_run_record(row: Mapping[str, Any], *, db_path: Path | str | None = None, merge_existing: bool = True) -> dict[str, Any]:
    return RunsDB(db_path).upsert_run_record(row, merge_existing=merge_existing)


def upsert_batch_record(row: Mapping[str, Any], *, db_path: Path | str | None = None, merge_existing: bool = True) -> dict[str, Any]:
    return RunsDB(db_path).upsert_batch_record(row, merge_existing=merge_existing)


def _merge_record(existing: Mapping[str, Any], incoming: Mapping[str, Any], columns: list[str]) -> dict[str, Any]:
    merged = {column: existing.get(column) for column in columns}
    for key, value in incoming.items():
        if key not in merged:
            continue
        if value is None and key not in {"favorite", "archived"}:
            continue
        merged[key] = value
    return merged


def _default_run_payload() -> dict[str, Any]:
    return {
        "run_id": "",
        "created_at": None,
        "strategy_id": "",
        "symbols": "",
        "start_date": None,
        "end_date": None,
        "data_provider": "",
        "total_return": None,
        "annual_return": None,
        "max_drawdown": None,
        "max_drawdown_duration_days": None,
        "sharpe": None,
        "sortino": None,
        "omega": None,
        "monthly_win_rate": None,
        "longest_losing_months": None,
        "payoff_ratio": None,
        "profit_factor": None,
        "trade_win_rate": None,
        "benchmark_type": "none",
        "benchmark_total_return": None,
        "strategy_excess_return": None,
        "order_count": None,
        "rebalance_count": None,
        "rejected_order_count": None,
        "partially_filled_order_count": None,
        "run_score": None,
        "title": "",
        "notes": "",
        "tags": "",
        "favorite": 0,
        "archived": 0,
        "batch_id": None,
        "parameter_set": "{}",
        "status": "ok",
        "metadata_status": "missing",
        "run_dir": "",
        "warnings": "[]",
        "updated_at": None,
    }


def _default_batch_payload() -> dict[str, Any]:
    return {
        "batch_id": "",
        "title": "",
        "status": "unknown",
        "total_runs": None,
        "succeeded_runs": None,
        "failed_runs": None,
        "created_at": None,
        "completed_at": None,
        "best_run_id": None,
        "best_metric": None,
        "tags": "",
        "notes": "",
        "parameter_grid": "{}",
        "base_config_summary": "{}",
        "warnings": "[]",
        "updated_at": None,
    }


def _clean_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (dict, list, tuple, set)):
        return value
    if isinstance(value, float) and pd.isna(value):
        return None
    try:
        if pd.isna(value):
            return None
    except Exception:
        pass
    if isinstance(value, (pd.Timestamp, pd.Timedelta)):
        return value.isoformat(sep=" ")
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:  # noqa: BLE001
            return value
    return value


def _text_or_none(value: Any) -> str | None:
    value = _clean_value(value)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _text_or_empty(value: Any) -> str:
    value = _clean_value(value)
    if value is None:
        return ""
    return str(value).strip()


def _int_or_none(value: Any) -> int | None:
    value = _clean_value(value)
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return int(numeric)


def _number_or_none(value: Any) -> float | None:
    value = _clean_value(value)
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)


def _json_text(value: Any, *, default: Any = None) -> str:
    value = _clean_value(value)
    if value is None:
        return json.dumps([] if default is None else default, ensure_ascii=False)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return "[]"
        try:
            json.loads(text)
            return text
        except Exception:
            pass
    if isinstance(value, (list, dict, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return json.dumps(value, ensure_ascii=False)


def _format_tags_value(value: Any) -> str:
    value = _clean_value(value)
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value if str(item).strip())
    return str(value)


def _parse_json_field(value: Any, default: Any) -> Any:
    value = _clean_value(value)
    if value is None:
        return default
    if isinstance(value, (list, dict)):
        return value
    text = str(value).strip()
    if not text:
        return default
    try:
        parsed = json.loads(text)
    except Exception:
        return default
    return parsed


def _parse_bool(value: Any) -> bool:
    value = _clean_value(value)
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(int(value))
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _parse_created_at(value: Any) -> str | None:
    value = _clean_value(value)
    if value is None:
        return None
    return str(value)


def _parse_runs_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=RUNS_TABLE_COLUMNS)
    result = frame.copy()
    for column in [
        "parameter_set",
        "warnings",
    ]:
        if column in result.columns:
            result[column] = result[column].apply(lambda value: _parse_json_field(value, {} if column == "parameter_set" else []))
    for column in ["favorite", "archived"]:
        if column in result.columns:
            result[column] = result[column].apply(_parse_bool)
    for column in [
        "created_at",
        "start_date",
        "end_date",
        "data_provider",
        "strategy_id",
        "symbols",
        "benchmark_type",
        "title",
        "notes",
        "tags",
        "batch_id",
        "status",
        "metadata_status",
        "run_dir",
        "updated_at",
    ]:
        if column in result.columns:
            result[column] = result[column].apply(_parse_created_at)
    numeric_columns = [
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
        "order_count",
        "rebalance_count",
        "rejected_order_count",
        "partially_filled_order_count",
        "run_score",
    ]
    for column in numeric_columns:
        if column in result.columns:
            result[column] = pd.to_numeric(result[column], errors="coerce")
    return result.reindex(columns=RUNS_TABLE_COLUMNS)


def _parse_batches_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=BATCHES_TABLE_COLUMNS)
    result = frame.copy()
    for column in ["parameter_grid", "base_config_summary", "warnings"]:
        if column in result.columns:
            result[column] = result[column].apply(lambda value: _parse_json_field(value, {} if column != "warnings" else []))
    for column in ["created_at", "completed_at", "best_run_id", "best_metric", "tags", "notes", "status", "title", "updated_at"]:
        if column in result.columns:
            result[column] = result[column].apply(_parse_created_at)
    for column in ["total_runs", "succeeded_runs", "failed_runs"]:
        if column in result.columns:
            result[column] = pd.to_numeric(result[column], errors="coerce")
    return result.reindex(columns=BATCHES_TABLE_COLUMNS)
