from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import shutil
import sqlite3
from typing import Any

from src.config import BACKUPS_DIR, CONFIGS_DIR, MARKET_DB_PATH, OMS_DIR, PAPER_TRADING_DIR, RUNS_DB_PATH
from src.notifications import NotificationManager
from src.data.daily_cache import DAILY_DB_PATH


@dataclass
class BackupResult:
    backup_id: str
    backup_dir: str
    files: list[str] = field(default_factory=list)
    total_size_bytes: int = 0
    status: str = "ok"
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "backup_id": self.backup_id,
            "backup_dir": self.backup_dir,
            "files": list(self.files),
            "total_size_bytes": int(self.total_size_bytes),
            "status": self.status,
            "error": self.error,
        }


class BackupManager:
    """File-level local backup manager."""

    def __init__(
        self,
        backup_dir: Path | str = BACKUPS_DIR,
        *,
        retention_days: int = 7,
        notification_manager: NotificationManager | None = None,
    ) -> None:
        self.backup_dir = Path(backup_dir)
        self.retention_days = int(retention_days)
        self.notification_manager = notification_manager or NotificationManager()
        self.backup_dir.mkdir(parents=True, exist_ok=True)

    def create_backup(self, *, backup_id: str | None = None, sources: list[Path | str] | None = None) -> BackupResult:
        backup_id = backup_id or f"backup_{datetime.now():%Y%m%d_%H%M%S}"
        target = self.backup_dir / backup_id
        target.mkdir(parents=True, exist_ok=True)
        result = BackupResult(backup_id=backup_id, backup_dir=str(target))
        for source in sources or self.default_sources():
            path = Path(source)
            if not path.exists():
                continue
            destination = target / path.name
            if path.is_dir():
                shutil.copytree(path, destination, dirs_exist_ok=True)
                copied_files = [item for item in destination.rglob("*") if item.is_file()]
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                if path.suffix == ".sqlite":
                    # Include committed WAL data in a consistent snapshot.
                    with closing(sqlite3.connect(path)) as source_db, closing(sqlite3.connect(destination)) as target_db:
                        source_db.backup(target_db)
                else:
                    shutil.copy2(path, destination)
                copied_files = [destination]
            for item in copied_files:
                result.files.append(str(item.relative_to(target)))
                result.total_size_bytes += item.stat().st_size
        (target / "backup_manifest.json").write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        self.notification_manager.send("INFO", "本地备份完成", f"{backup_id}: {result.total_size_bytes} bytes")
        return result

    def restore_backup(self, backup_id: str, *, destination_root: Path | str | None = None, restore_map: dict[str, Path | str] | None = None) -> list[Path]:
        source_dir = self.backup_dir / backup_id
        if not source_dir.exists():
            raise FileNotFoundError(f"backup not found: {backup_id}")
        restored: list[Path] = []
        if restore_map:
            for name, destination in restore_map.items():
                source = source_dir / name
                if not source.exists():
                    continue
                target = Path(destination)
                self._copy_path(source, target)
                restored.append(target)
            return restored
        root = Path(destination_root or ".")
        for item in source_dir.iterdir():
            if item.name == "backup_manifest.json":
                continue
            target = root / item.name
            self._copy_path(item, target)
            restored.append(target)
        return restored

    def cleanup_old_backups(self, *, keep: int | None = None) -> int:
        keep_count = int(self.retention_days if keep is None else keep)
        backups = sorted([item for item in self.backup_dir.iterdir() if item.is_dir()], key=lambda item: item.stat().st_mtime, reverse=True)
        removed = 0
        for path in backups[keep_count:]:
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
        return removed

    def latest_backup(self) -> dict[str, Any] | None:
        manifests = sorted(self.backup_dir.glob("*/backup_manifest.json"), key=lambda item: item.stat().st_mtime, reverse=True)
        if not manifests:
            return None
        try:
            return json.loads(manifests[0].read_text(encoding="utf-8"))
        except Exception:
            return None

    def default_sources(self) -> list[Path]:
        return [DAILY_DB_PATH, MARKET_DB_PATH, RUNS_DB_PATH, CONFIGS_DIR, PAPER_TRADING_DIR, OMS_DIR]

    def _copy_path(self, source: Path, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
