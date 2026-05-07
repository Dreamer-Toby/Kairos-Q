from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence
import json

import duckdb
import pandas as pd

from src.data.db import get_market_db_path


CORPORATE_ACTION_COLUMNS = [
    "symbol",
    "action_type",
    "ex_date",
    "detail",
    "created_at",
]


@dataclass(frozen=True)
class CorporateActionRecord:
    symbol: str
    action_type: str
    ex_date: str
    detail: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": str(self.symbol),
            "action_type": str(self.action_type),
            "ex_date": str(self.ex_date),
            "detail": dict(self.detail),
            "created_at": self.created_at,
        }


class CorporateActionLogError(RuntimeError):
    """Raised when the corporate action log cannot be accessed."""


class CorporateActionLog:
    """DuckDB-backed log of known corporate actions."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = get_market_db_path(db_path=db_path)

    def ensure_schema(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as con:
            con.execute(
                """
                CREATE TABLE IF NOT EXISTS corporate_actions (
                    symbol VARCHAR NOT NULL,
                    action_type VARCHAR NOT NULL,
                    ex_date DATE NOT NULL,
                    detail VARCHAR,
                    created_at TIMESTAMP NOT NULL
                )
                """
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_corporate_actions_symbol ON corporate_actions(symbol, ex_date)")

    def add_action(
        self,
        symbol: str,
        action_type: str,
        ex_date: date | str | pd.Timestamp,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        record = CorporateActionRecord(
            symbol=str(symbol).strip(),
            action_type=str(action_type).strip(),
            ex_date=_date_text(ex_date),
            detail=dict(detail or {}),
            created_at=_now_text(),
        )
        if not record.symbol:
            raise ValueError("symbol 不能为空")
        if not record.action_type:
            raise ValueError("action_type 不能为空")
        self.ensure_schema()
        with self._connect() as con:
            con.execute(
                """
                INSERT INTO corporate_actions (symbol, action_type, ex_date, detail, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [record.symbol, record.action_type, pd.Timestamp(record.ex_date).date(), json.dumps(record.detail, ensure_ascii=False), pd.Timestamp(record.created_at).to_pydatetime()],
            )

    def list_actions(
        self,
        *,
        symbols: Sequence[str] | None = None,
        symbol: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        action_type: str | None = None,
    ) -> pd.DataFrame:
        self.ensure_schema()
        clauses: list[str] = []
        params: list[Any] = []
        selected_symbols = [str(item).strip() for item in (symbols or []) if str(item).strip()]
        if symbol:
            selected_symbols.append(str(symbol).strip())
        selected_symbols = list(dict.fromkeys(selected_symbols))
        if selected_symbols:
            placeholders = ",".join("?" for _ in selected_symbols)
            clauses.append(f"symbol IN ({placeholders})")
            params.extend(selected_symbols)
        if start_date is not None:
            clauses.append("ex_date >= ?")
            params.append(pd.Timestamp(start_date).date())
        if end_date is not None:
            clauses.append("ex_date <= ?")
            params.append(pd.Timestamp(end_date).date())
        if action_type:
            clauses.append("action_type = ?")
            params.append(str(action_type))

        sql = """
            SELECT symbol, action_type, ex_date, detail, created_at
            FROM corporate_actions
        """
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY ex_date, symbol, action_type"
        try:
            with self._connect() as con:
                frame = con.execute(sql, params).fetchdf()
        except Exception as exc:  # noqa: BLE001
            raise CorporateActionLogError(f"读取公司行为日志失败: {exc}") from exc
        return _normalize_actions_frame(frame)

    def actions_in_period(
        self,
        symbols: Sequence[str],
        start_date: date | str,
        end_date: date | str,
    ) -> pd.DataFrame:
        return self.list_actions(symbols=symbols, start_date=start_date, end_date=end_date)

    @contextmanager
    def _connect(self) -> Any:
        con = duckdb.connect(str(self.db_path))
        try:
            yield con
        finally:
            con.close()

    def __enter__(self) -> "CorporateActionLog":
        self.ensure_schema()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # noqa: ANN001
        return None


def build_corporate_action_warnings(
    symbols: Sequence[str],
    start_date: date | str,
    end_date: date | str,
    *,
    db_path: Path | str | None = None,
) -> list[str]:
    log = CorporateActionLog(db_path)
    try:
        frame = log.actions_in_period(symbols, start_date, end_date)
    except Exception as exc:  # noqa: BLE001
        return [f"corporate_action_log_unavailable:{exc}"]
    warnings: list[str] = []
    if frame.empty:
        return warnings
    for _, row in frame.iterrows():
        detail = row.get("detail")
        warnings.append(
            f"{row.get('symbol')} 在 {pd.Timestamp(row.get('ex_date')).strftime('%Y-%m-%d')} 发生 {row.get('action_type')} 公司行为"
            f"{_detail_suffix(detail)}。"
        )
    return _deduplicate(warnings)


def _normalize_actions_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=CORPORATE_ACTION_COLUMNS)
    result = frame.copy()
    result["symbol"] = result["symbol"].astype(str)
    result["action_type"] = result["action_type"].astype(str)
    result["ex_date"] = pd.to_datetime(result["ex_date"], errors="coerce")
    result["created_at"] = pd.to_datetime(result["created_at"], errors="coerce")
    result["detail"] = result["detail"].apply(_parse_detail)
    return result.reindex(columns=CORPORATE_ACTION_COLUMNS)


def _parse_detail(value: Any) -> dict[str, Any]:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except Exception:
            return {"text": text}
        return parsed if isinstance(parsed, dict) else {"value": parsed}
    return {"value": value}


def _detail_suffix(detail: Any) -> str:
    parsed = _parse_detail(detail)
    if not parsed:
        return ""
    return f"：{json.dumps(parsed, ensure_ascii=False)}"


def _date_text(value: date | str | pd.Timestamp) -> str:
    return pd.Timestamp(value).strftime("%Y-%m-%d")


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _deduplicate(values: Sequence[str]) -> list[str]:
    deduped: list[str] = []
    for value in values:
        if value and value not in deduped:
            deduped.append(value)
    return deduped
