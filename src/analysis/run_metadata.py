from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

import json
import warnings

from src.analysis.db import RunsDB, get_runs_db_path


METADATA_FILENAME = "metadata.json"


@dataclass(frozen=True)
class RunMetadataRecord:
    run_id: str
    title: str = ""
    notes: str = ""
    tags: list[str] = field(default_factory=list)
    favorite: bool = False
    archived: bool = False
    batch_id: str | None = None
    parameter_set: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None
    updated_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "title": self.title,
            "notes": self.notes,
            "tags": list(self.tags),
            "favorite": bool(self.favorite),
            "archived": bool(self.archived),
            "batch_id": self.batch_id,
            "parameter_set": dict(self.parameter_set),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class RunMetadataBundle:
    metadata: RunMetadataRecord
    metadata_status: str
    warnings: list[str] = field(default_factory=list)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.metadata, name)

    def to_row(self) -> dict[str, Any]:
        row = self.metadata.to_dict()
        row["metadata_status"] = self.metadata_status
        row["warnings"] = self.warnings
        return row


def get_default_metadata(run_id: str) -> RunMetadataRecord:
    return RunMetadataRecord(run_id=run_id)


def load_run_metadata(run_dir: Path | str) -> RunMetadataBundle:
    run_dir = Path(run_dir)
    run_id = run_dir.name
    metadata_path = run_dir / METADATA_FILENAME
    if not metadata_path.exists():
        db_record = _load_metadata_from_sqlite(run_dir)
        if db_record is not None:
            return RunMetadataBundle(
                metadata=db_record,
                metadata_status="db_fallback",
                warnings=["missing_metadata.json"],
            )
        return RunMetadataBundle(metadata=get_default_metadata(run_id), metadata_status="missing", warnings=[])

    try:
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - metadata is optional and must not break the run index.
        db_record = _load_metadata_from_sqlite(run_dir)
        if db_record is not None:
            return RunMetadataBundle(
                metadata=db_record,
                metadata_status="db_fallback",
                warnings=[f"invalid_metadata.json:{exc}"],
            )
        return RunMetadataBundle(
            metadata=get_default_metadata(run_id),
            metadata_status="error",
            warnings=[f"invalid_metadata.json:{exc}"],
        )

    if not isinstance(payload, dict):
        return RunMetadataBundle(
            metadata=get_default_metadata(run_id),
            metadata_status="error",
            warnings=["invalid_metadata.json:not_an_object"],
        )

    try:
        metadata = _record_from_mapping(run_id, payload)
    except Exception as exc:  # noqa: BLE001
        return RunMetadataBundle(
            metadata=get_default_metadata(run_id),
            metadata_status="error",
            warnings=[f"invalid_metadata.json:{exc}"],
        )
    return RunMetadataBundle(metadata=metadata, metadata_status="ok", warnings=[])


def save_run_metadata(run_dir: Path | str, metadata: RunMetadataRecord | RunMetadataBundle | Mapping[str, Any]) -> RunMetadataBundle:
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    record = _coerce_record(run_dir.name, metadata)
    now = _now_text()
    if not record.created_at:
        record = RunMetadataRecord(**{**record.to_dict(), "created_at": now})
    record = RunMetadataRecord(**{**record.to_dict(), "updated_at": now})
    payload = record.to_dict()
    (run_dir / METADATA_FILENAME).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _sync_metadata_to_sqlite(run_dir, record)
    return RunMetadataBundle(metadata=record, metadata_status="ok", warnings=[])


def update_run_metadata(run_dir: Path | str, updates: Mapping[str, Any]) -> RunMetadataBundle:
    run_dir = Path(run_dir)
    bundle = load_run_metadata(run_dir)
    record = bundle.metadata
    data = record.to_dict()
    for key, value in updates.items():
        if key == "run_id":
            continue
        if key == "tags":
            data["tags"] = _coerce_tags(value)
        elif key in {"favorite", "archived"}:
            data[key] = bool(value)
        elif key in {"title", "notes"}:
            data[key] = str(value or "")
        elif key == "batch_id":
            data[key] = _maybe_text(value)
        elif key == "parameter_set":
            data[key] = _coerce_mapping(value)
        elif key in {"created_at", "updated_at"} and value is not None:
            data[key] = str(value)
    return save_run_metadata(run_dir, RunMetadataRecord(**data))


def format_tags(tags: list[str] | tuple[str, ...] | None) -> str:
    return ", ".join(str(tag) for tag in tags or [])


def parse_tags(raw_text: str | None) -> list[str]:
    if not raw_text:
        return []
    tags: list[str] = []
    for token in raw_text.replace("，", ",").replace("\n", ",").split(","):
        tag = token.strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _record_from_mapping(run_id: str, payload: Mapping[str, Any]) -> RunMetadataRecord:
    payload_run_id = str(payload.get("run_id") or run_id)
    return RunMetadataRecord(
        run_id=payload_run_id,
        title=str(payload.get("title") or ""),
        notes=str(payload.get("notes") or ""),
        tags=_coerce_tags(payload.get("tags")),
        favorite=bool(payload.get("favorite", False)),
        archived=bool(payload.get("archived", False)),
        batch_id=_maybe_text(payload.get("batch_id")),
        parameter_set=_coerce_mapping(payload.get("parameter_set")),
        created_at=_maybe_text(payload.get("created_at")),
        updated_at=_maybe_text(payload.get("updated_at")),
    )


def _coerce_record(run_id: str, metadata: RunMetadataRecord | RunMetadataBundle | Mapping[str, Any]) -> RunMetadataRecord:
    if isinstance(metadata, RunMetadataBundle):
        return metadata.metadata
    if isinstance(metadata, RunMetadataRecord):
        return metadata
    if isinstance(metadata, Mapping):
        return _record_from_mapping(run_id, metadata)
    raise TypeError(f"unsupported metadata type: {type(metadata)!r}")


def _coerce_tags(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item).strip() for item in value if str(item).strip()]
    if value is None:
        return []
    return parse_tags(str(value))


def _coerce_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return {str(key): item for key, item in value.items()}
    return {}


def _maybe_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    return str(value)


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _load_metadata_from_sqlite(run_dir: Path) -> RunMetadataRecord | None:
    try:
        row = RunsDB(get_runs_db_path(run_dir.parent)).get_run(run_dir.name)
    except Exception:
        return None
    if not row:
        return None
    return RunMetadataRecord(
        run_id=str(row.get("run_id") or run_dir.name),
        title=str(row.get("title") or ""),
        notes=str(row.get("notes") or ""),
        tags=_coerce_tags(row.get("tags")),
        favorite=bool(row.get("favorite", False)),
        archived=bool(row.get("archived", False)),
        batch_id=_maybe_text(row.get("batch_id")),
        parameter_set=_coerce_mapping(row.get("parameter_set")),
        created_at=_maybe_text(row.get("created_at")),
        updated_at=_maybe_text(row.get("updated_at")),
    )


def _sync_metadata_to_sqlite(run_dir: Path, record: RunMetadataRecord) -> None:
    try:
        RunsDB(get_runs_db_path(run_dir.parent)).upsert_run_record(
            {
                "run_id": record.run_id,
                "title": record.title,
                "notes": record.notes,
                "tags": list(record.tags),
                "favorite": record.favorite,
                "archived": record.archived,
                "batch_id": record.batch_id,
                "parameter_set": dict(record.parameter_set),
                "updated_at": record.updated_at,
                "metadata_status": "ok",
            }
        )
    except Exception as exc:  # noqa: BLE001 - JSON remains the source fallback.
        warnings.warn(f"SQLite metadata 同步失败: {run_dir.name}: {exc}", RuntimeWarning, stacklevel=2)
