from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pandas as pd

from src.data.symbol_utils import normalize_symbol


@dataclass
class ExternalSignal:
    date: str
    symbol: str | None
    signal_type: str
    value: float
    confidence: float
    source: str
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def __post_init__(self) -> None:
        self.date = pd.Timestamp(self.date).strftime("%Y-%m-%d")
        self.symbol = None if _is_blank_symbol(self.symbol) else normalize_symbol(self.symbol)
        self.signal_type = str(self.signal_type or "custom")
        self.value = float(self.value)
        self.confidence = max(0.0, min(1.0, float(self.confidence)))
        self.source = str(self.source or "unknown")
        self.metadata = dict(self.metadata or {})
        self.created_at = pd.Timestamp(self.created_at).isoformat()

    def to_record(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "symbol": self.symbol,
            "signal_type": self.signal_type,
            "value": self.value,
            "confidence": self.confidence,
            "source": self.source,
            "metadata": self.metadata,
            "created_at": self.created_at,
        }

    @classmethod
    def from_mapping(cls, payload: dict[str, Any]) -> "ExternalSignal":
        return cls(
            date=str(payload.get("date")),
            symbol=payload.get("symbol"),
            signal_type=str(payload.get("signal_type", "custom")),
            value=float(payload.get("value", 0.0)),
            confidence=float(payload.get("confidence", 1.0)),
            source=str(payload.get("source", "unknown")),
            metadata=_metadata_dict(payload.get("metadata")),
            created_at=str(payload.get("created_at") or datetime.now().isoformat(timespec="seconds")),
        )


def _metadata_dict(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    return {"raw": value}


def _is_blank_symbol(value: Any) -> bool:
    if value is None:
        return True
    text = str(value).strip()
    return text == "" or text.lower() in {"nan", "none", "null", "<na>"}
