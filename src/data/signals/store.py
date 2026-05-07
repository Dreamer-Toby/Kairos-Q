from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from src.data.db import MarketDB, get_market_db_path
from src.data.signals.base import ExternalSignal
from src.data.symbol_utils import normalize_symbol


class SignalStore:
    """DuckDB-backed store for external agent and alternative-data signals."""

    def __init__(self, db_path: Path | str | None = None, *, retention_days: int = 365) -> None:
        self.market_db = MarketDB(get_market_db_path(db_path=db_path))
        self.retention_days = int(retention_days)

    def write_signal(self, signal: ExternalSignal) -> int:
        return self.write_signals([signal])

    def write_signals(self, signals: list[ExternalSignal]) -> int:
        if not signals:
            return 0
        rows = [signal.to_record() for signal in signals]
        frame = pd.DataFrame(rows)
        frame["metadata_json"] = frame["metadata"].map(lambda payload: json.dumps(payload or {}, ensure_ascii=False, sort_keys=True, default=str))
        inserted = self.market_db.insert_external_signals(frame)
        self.cleanup()
        return inserted

    def read_signals(
        self,
        date: str | pd.Timestamp,
        symbol: str | None = None,
        signal_type: str | None = None,
        source: str | None = None,
    ) -> list[ExternalSignal]:
        frame = self.market_db.load_external_signals(
            date=date,
            symbol=normalize_symbol(symbol) if symbol else None,
            signal_type=signal_type,
            source=source,
        )
        return [_signal_from_row(row) for row in frame.to_dict(orient="records")]

    def read_signals_range(
        self,
        start_date: str | pd.Timestamp,
        end_date: str | pd.Timestamp,
        *,
        symbol: str | None = None,
        signal_type: str | None = None,
        source: str | None = None,
    ) -> pd.DataFrame:
        frame = self.market_db.load_external_signals(
            start_date=start_date,
            end_date=end_date,
            symbol=normalize_symbol(symbol) if symbol else None,
            signal_type=signal_type,
            source=source,
        )
        if frame.empty:
            return pd.DataFrame(columns=["date", "symbol", "signal_type", "value", "confidence", "source", "metadata", "created_at"])
        result = frame.copy()
        result["date"] = pd.to_datetime(result["date"], errors="coerce").dt.strftime("%Y-%m-%d")
        result["created_at"] = pd.to_datetime(result["created_at"], errors="coerce").dt.strftime("%Y-%m-%dT%H:%M:%S")
        result["metadata"] = result["metadata_json"].map(_json_to_dict)
        return result[["date", "symbol", "signal_type", "value", "confidence", "source", "metadata", "created_at"]].reset_index(drop=True)

    def latest_signal(self, symbol: str, signal_type: str | None = None) -> ExternalSignal | None:
        frame = self.market_db.load_external_signals(symbol=normalize_symbol(symbol), signal_type=signal_type)
        if frame.empty:
            return None
        row = frame.sort_values(["date", "created_at"]).iloc[-1].to_dict()
        return _signal_from_row(row)

    def cleanup(self, *, now: datetime | None = None) -> int:
        return self.market_db.delete_old_external_signals(retention_days=self.retention_days, now=now)


def _signal_from_row(row: dict[str, Any]) -> ExternalSignal:
    return ExternalSignal(
        date=pd.Timestamp(row["date"]).strftime("%Y-%m-%d"),
        symbol=row.get("symbol"),
        signal_type=str(row.get("signal_type", "custom")),
        value=float(row.get("value", 0.0)),
        confidence=float(row.get("confidence", 1.0)),
        source=str(row.get("source", "unknown")),
        metadata=_json_to_dict(row.get("metadata_json") or row.get("metadata")),
        created_at=pd.Timestamp(row.get("created_at")).isoformat(),
    )


def _json_to_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return {}
    try:
        parsed = json.loads(str(value))
    except json.JSONDecodeError:
        return {"raw": str(value)}
    return parsed if isinstance(parsed, dict) else {"raw": parsed}
