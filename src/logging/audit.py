from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from src.config import AUDIT_LOGS_DIR


class AuditLogger:
    """Append-only JSON Lines logger for trading decision audit events."""

    def __init__(self, audit_dir: Path | str = AUDIT_LOGS_DIR) -> None:
        self.audit_dir = Path(audit_dir)
        self.audit_dir.mkdir(parents=True, exist_ok=True)

    def log_event(self, event_type: str, payload: Mapping[str, Any]) -> Path:
        record = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "event_type": str(event_type),
            **_serialize(payload),
        }
        path = self._path_for_today()
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        return path

    def log_signal(self, *, date: Any, strategy_id: str, target_weights: Mapping[str, float]) -> Path:
        return self.log_event(
            "signal_generated",
            {"date": _date_text(date), "strategy_id": strategy_id, "target_weights": dict(target_weights)},
        )

    def log_risk_adjustment(self, *, date: Any, before: Mapping[str, float], after: Mapping[str, float], rules: list[str]) -> Path:
        return self.log_event(
            "risk_adjustment",
            {"date": _date_text(date), "before": dict(before), "after": dict(after), "rules": list(rules)},
        )

    def log_order(self, *, date: Any, orders: list[Mapping[str, Any]]) -> Path:
        return self.log_event("orders_generated", {"date": _date_text(date), "orders": list(orders)})

    def log_market_constraint(self, *, date: Any, symbol: str, status: str, reason: str | None = None) -> Path:
        return self.log_event(
            "market_constraint",
            {"date": _date_text(date), "symbol": symbol, "status": status, "reason": reason},
        )

    def log_execution(self, *, date: Any, execution: Mapping[str, Any]) -> Path:
        return self.log_event("execution_result", {"date": _date_text(date), "execution": dict(execution)})

    def _path_for_today(self) -> Path:
        return self.audit_dir / f"audit_{datetime.now():%Y%m%d}.jsonl"


def read_recent_audit_events(audit_dir: Path | str = AUDIT_LOGS_DIR, *, limit: int = 100) -> list[dict[str, Any]]:
    directory = Path(audit_dir)
    if not directory.exists():
        return []
    paths = sorted(directory.glob("audit_*.jsonl"))
    records: list[dict[str, Any]] = []
    for path in paths[-5:]:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return records[-int(limit) :]


def _serialize(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _serialize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value


def _date_text(value: Any) -> str:
    try:
        return pd.Timestamp(value).strftime("%Y-%m-%d")
    except Exception:
        return str(value)
