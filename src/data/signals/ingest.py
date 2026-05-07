from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import SIGNALS_DIR
from src.data.signals.base import ExternalSignal
from src.data.signals.store import SignalStore


SIGNAL_DIR = SIGNALS_DIR


class FileSignalIngester:
    """Import JSON and CSV external signal files from a local directory."""

    def __init__(self, signal_dir: Path | str = SIGNAL_DIR, store: SignalStore | None = None) -> None:
        self.signal_dir = Path(signal_dir)
        self.store = store or SignalStore()

    def ingest_file(self, path: Path | str) -> int:
        signals = self.parse_file(path)
        return self.store.write_signals(signals)

    def ingest_all(self) -> int:
        if not self.signal_dir.exists():
            return 0
        total = 0
        for path in sorted(self.signal_dir.iterdir()):
            if path.suffix.lower() in {".json", ".csv"}:
                total += self.ingest_file(path)
        return total

    def parse_file(self, path: Path | str) -> list[ExternalSignal]:
        source_path = Path(path)
        suffix = source_path.suffix.lower()
        if suffix == ".json":
            payload = json.loads(source_path.read_text(encoding="utf-8"))
            rows = payload if isinstance(payload, list) else [payload]
        elif suffix == ".csv":
            rows = pd.read_csv(source_path).to_dict(orient="records")
        else:
            raise ValueError(f"不支持的信号文件类型: {source_path.suffix}")
        return [ExternalSignal.from_mapping(_normalize_payload(row)) for row in rows]


class WebhookSignalReceiver:
    """Parse a future HTTP POST payload and write it into SignalStore."""

    def __init__(self, store: SignalStore | None = None) -> None:
        self.store = store or SignalStore()

    def parse_payload(self, payload: dict[str, Any] | list[dict[str, Any]]) -> list[ExternalSignal]:
        rows = payload if isinstance(payload, list) else [payload]
        return [ExternalSignal.from_mapping(_normalize_payload(row)) for row in rows]

    def receive(self, payload: dict[str, Any] | list[dict[str, Any]]) -> int:
        return self.store.write_signals(self.parse_payload(payload))


def _normalize_payload(payload: dict[str, Any]) -> dict[str, Any]:
    result = dict(payload)
    if "metadata" in result and isinstance(result["metadata"], str):
        text = result["metadata"].strip()
        if text:
            try:
                result["metadata"] = json.loads(text)
            except json.JSONDecodeError:
                result["metadata"] = {"raw": text}
        else:
            result["metadata"] = {}
    return result
