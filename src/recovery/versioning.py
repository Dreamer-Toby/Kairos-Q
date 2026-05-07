from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
from typing import Any

from src.config import CONFIGS_DIR, PROJECT_ROOT


@dataclass
class VersionInfo:
    timestamp: str
    git_commit: str | None
    strategy_file_hashes: dict[str, str] = field(default_factory=dict)
    config_file_hashes: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "git_commit": self.git_commit,
            "strategy_file_hashes": dict(self.strategy_file_hashes),
            "config_file_hashes": dict(self.config_file_hashes),
        }


class VersionTracker:
    """Record source/config version information without requiring git."""

    def __init__(self, project_root: Path | str = PROJECT_ROOT) -> None:
        self.project_root = Path(project_root)

    def collect(self, *, strategy_files: list[Path | str] | None = None, config_files: list[Path | str] | None = None) -> VersionInfo:
        strategy_paths = [Path(path) for path in strategy_files] if strategy_files is not None else list((self.project_root / "src" / "strategies").glob("*.py"))
        config_paths = [Path(path) for path in config_files] if config_files is not None else list(CONFIGS_DIR.glob("*.json")) if CONFIGS_DIR.exists() else []
        return VersionInfo(
            timestamp=datetime.now().isoformat(timespec="seconds"),
            git_commit=self.git_commit(),
            strategy_file_hashes={_relative(path, self.project_root): self.file_hash(path) for path in strategy_paths if path.exists() and path.is_file()},
            config_file_hashes={_relative(path, self.project_root): self.file_hash(path) for path in config_paths if path.exists() and path.is_file()},
        )

    def write_version_info(self, target_dir: Path | str, *, strategy_files: list[Path | str] | None = None, config_files: list[Path | str] | None = None) -> Path:
        target = Path(target_dir)
        target.mkdir(parents=True, exist_ok=True)
        path = target / "version_info.json"
        path.write_text(json.dumps(self.collect(strategy_files=strategy_files, config_files=config_files).to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def git_commit(self) -> str | None:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=self.project_root,
                check=True,
                capture_output=True,
                text=True,
                timeout=3,
            )
        except Exception:
            return None
        commit = result.stdout.strip()
        return commit or None

    def file_hash(self, path: Path | str) -> str:
        digest = hashlib.md5()
        with Path(path).open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()


def _relative(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except Exception:
        return str(path)
