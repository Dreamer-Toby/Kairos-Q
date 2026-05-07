from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Mapping

from src.config import CHECKPOINTS_DIR


@dataclass(frozen=True)
class Checkpoint:
    timestamp: str
    module: str
    state_data: dict[str, Any]
    version: str
    path: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "module": self.module,
            "state_data": self.state_data,
            "version": self.version,
            "path": self.path,
        }


class CheckpointManager:
    """JSON checkpoint writer for runtime state snapshots."""

    def __init__(self, checkpoint_dir: Path | str = CHECKPOINTS_DIR, *, retention: int = 30, version: str = "1") -> None:
        self.checkpoint_dir = Path(checkpoint_dir)
        self.retention = int(retention)
        self.version = str(version)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    def write_checkpoint(self, module: str, state_data: Mapping[str, Any]) -> Path:
        timestamp = datetime.now().isoformat(timespec="seconds")
        safe_module = _safe_name(module)
        path = self.checkpoint_dir / f"{safe_module}_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
        payload = {
            "timestamp": timestamp,
            "module": str(module),
            "state_data": _jsonable(dict(state_data)),
            "version": self.version,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        self.cleanup(module=str(module))
        return path

    def list_checkpoints(self, module: str | None = None) -> list[Checkpoint]:
        paths = sorted(self.checkpoint_dir.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True)
        checkpoints: list[Checkpoint] = []
        for path in paths:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if module is not None and payload.get("module") != module:
                continue
            checkpoints.append(
                Checkpoint(
                    timestamp=str(payload.get("timestamp", "")),
                    module=str(payload.get("module", "")),
                    state_data=dict(payload.get("state_data") or {}),
                    version=str(payload.get("version", "")),
                    path=str(path),
                )
            )
        return checkpoints

    def latest(self, module: str) -> Checkpoint | None:
        checkpoints = self.list_checkpoints(module)
        return checkpoints[0] if checkpoints else None

    def read_checkpoint(self, path: Path | str) -> Checkpoint:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        return Checkpoint(
            timestamp=str(payload.get("timestamp", "")),
            module=str(payload.get("module", "")),
            state_data=dict(payload.get("state_data") or {}),
            version=str(payload.get("version", "")),
            path=str(path),
        )

    def cleanup(self, module: str | None = None, *, keep: int | None = None) -> int:
        keep_count = int(self.retention if keep is None else keep)
        checkpoints = self.list_checkpoints(module)
        removed = 0
        for checkpoint in checkpoints[keep_count:]:
            try:
                Path(checkpoint.path).unlink()
                removed += 1
            except FileNotFoundError:
                continue
        return removed


def _safe_name(value: str) -> str:
    return "".join(char if char.isalnum() or char in {"-", "_"} else "_" for char in str(value))


def _jsonable(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime,)):
        return value.isoformat(timespec="seconds")
    if hasattr(value, "to_dict"):
        return _jsonable(value.to_dict())
    if hasattr(value, "item"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value
