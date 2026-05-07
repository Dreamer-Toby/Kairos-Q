from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import CACHE_DIR
from src.data.db import MarketDB, get_market_db_path


CACHE_FILE_SUFFIXES = {".csv", ".pickle", ".pkl", ".parquet"}


@dataclass
class CacheEntry:
    symbol: str
    provider: str
    file_path: str
    file_size_bytes: int
    created_at: str
    rows: int
    start_date: str | None
    end_date: str | None
    expired: bool


@dataclass
class CacheIndex:
    entries: list[CacheEntry]
    total_size_bytes: int
    total_files: int
    warnings: list[str] = field(default_factory=list)


class CacheManager:
    """管理 DuckDB 行情缓存，并在数据库不可用时回退到旧文件缓存。"""

    def __init__(self, cache_dir: Path | str = CACHE_DIR, db_path: Path | str | None = None) -> None:
        self.cache_dir = Path(cache_dir)
        self.db_path = get_market_db_path(self.cache_dir, db_path=db_path)
        self.market_db = MarketDB(self.db_path)

    def build_index(self, ttl_hours: int = 24) -> CacheIndex:
        warnings: list[str] = []
        try:
            if not self.db_path.exists() and self._cache_files():
                warnings.extend(self.market_db.migrate_legacy_cache_files(self.cache_dir))
            versions = self.market_db.list_versions()
            if versions.empty:
                return CacheIndex(entries=[], total_size_bytes=0, total_files=0, warnings=warnings)
            entries = [
                self._entry_from_version(row, ttl_hours=ttl_hours)
                for row in versions.to_dict(orient="records")
            ]
            total_size = sum(entry.file_size_bytes for entry in entries)
            return CacheIndex(entries=entries, total_size_bytes=total_size, total_files=len(entries), warnings=warnings)
        except Exception as exc:  # noqa: BLE001 - cache management must remain usable if DuckDB is damaged.
            warnings.append(f"duckdb_cache_index_failed:{exc}")
            fallback = self._build_file_index(ttl_hours=ttl_hours)
            fallback.warnings = [*warnings, *fallback.warnings]
            return fallback

    def _build_file_index(self, ttl_hours: int = 24) -> CacheIndex:
        if not self.cache_dir.exists():
            return CacheIndex(entries=[], total_size_bytes=0, total_files=0, warnings=[])

        entries: list[CacheEntry] = []
        warnings: list[str] = []
        for path in sorted(self._cache_files()):
            stat = path.stat()
            meta = {"rows": 0, "start_date": None, "end_date": None}
            try:
                meta = self._read_file_metadata(path)
            except Exception as exc:  # noqa: BLE001 - one bad cache file must not break the index.
                warnings.append(f"{path.name}: {exc}")
            entries.append(
                CacheEntry(
                    symbol=_symbol_from_path(path),
                    provider=_provider_from_path(path),
                    file_path=str(path),
                    file_size_bytes=int(stat.st_size),
                    created_at=_mtime_iso(path),
                    rows=int(meta.get("rows", 0)),
                    start_date=meta.get("start_date"),
                    end_date=meta.get("end_date"),
                    expired=self.is_expired(path, ttl_hours=ttl_hours),
                )
            )
        total_size = sum(entry.file_size_bytes for entry in entries)
        return CacheIndex(entries=entries, total_size_bytes=total_size, total_files=len(entries), warnings=warnings)

    def is_expired(self, file_path: Path | str, ttl_hours: int = 24) -> bool:
        version_id = _version_id_from_entry_path(file_path)
        if version_id:
            try:
                return self.market_db.version_is_expired(version_id, ttl_hours=ttl_hours)
            except Exception:
                return True
        path = Path(file_path)
        if ttl_hours <= 0:
            return True
        try:
            modified = datetime.fromtimestamp(path.stat().st_mtime)
        except OSError:
            return True
        return datetime.now() - modified > timedelta(hours=ttl_hours)

    def clear_symbol(self, symbol: str) -> int:
        if self.db_path.exists():
            try:
                return self.market_db.delete_symbol(str(symbol).strip())
            except Exception:
                pass
        target = str(symbol).strip()
        deleted = 0
        for path in list(self._cache_files()):
            if _symbol_from_path(path) == target:
                deleted += _unlink_file(path)
        return deleted

    def clear_expired(self, ttl_hours: int = 24) -> int:
        if self.db_path.exists():
            try:
                return self.market_db.delete_expired(ttl_hours=ttl_hours)
            except Exception:
                pass
        deleted = 0
        for path in list(self._cache_files()):
            if self.is_expired(path, ttl_hours=ttl_hours):
                deleted += _unlink_file(path)
        return deleted

    def clear_all(self) -> int:
        if self.db_path.exists():
            try:
                return self.market_db.delete_all()
            except Exception:
                pass
        deleted = 0
        for path in list(self._cache_files()):
            deleted += _unlink_file(path)
        return deleted

    def export_index_dataframe(self, ttl_hours: int = 24) -> pd.DataFrame:
        index = self.build_index(ttl_hours=ttl_hours)
        return pd.DataFrame(
            [entry.__dict__ for entry in index.entries],
            columns=[
                "symbol",
                "provider",
                "file_path",
                "file_size_bytes",
                "created_at",
                "rows",
                "start_date",
                "end_date",
                "expired",
            ],
        )

    def _cache_files(self) -> list[Path]:
        if not self.cache_dir.exists():
            return []
        return [
            path
            for path in self.cache_dir.iterdir()
            if path.is_file() and path.suffix.lower() in CACHE_FILE_SUFFIXES
        ]

    def _read_file_metadata(self, path: Path) -> dict[str, object]:
        if path.suffix.lower() != ".csv":
            return {"rows": 0, "start_date": None, "end_date": None}
        try:
            frame = pd.read_csv(path)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"cache_csv_read_failed:{exc}") from exc
        if frame.empty:
            return {"rows": 0, "start_date": None, "end_date": None}
        date_column = "date" if "date" in frame.columns else frame.columns[0]
        dates = pd.to_datetime(frame[date_column], errors="coerce").dropna()
        return {
            "rows": int(len(frame)),
            "start_date": dates.min().strftime("%Y-%m-%d") if not dates.empty else None,
            "end_date": dates.max().strftime("%Y-%m-%d") if not dates.empty else None,
        }

    def _entry_from_version(self, row: dict[str, Any], *, ttl_hours: int) -> CacheEntry:
        version_id = str(row.get("version_id") or "")
        updated_at = pd.to_datetime(row.get("updated_at"), errors="coerce")
        fetched_at = pd.to_datetime(row.get("fetched_at"), errors="coerce")
        created_at = fetched_at if not pd.isna(fetched_at) else updated_at
        return CacheEntry(
            symbol=str(row.get("symbol") or ""),
            provider=str(row.get("provider") or "unknown"),
            file_path=f"{self.db_path}::version:{version_id}",
            file_size_bytes=int(pd.to_numeric(pd.Series([row.get("byte_size_bytes")]), errors="coerce").fillna(0).iloc[0]),
            created_at=_timestamp_iso(created_at),
            rows=int(pd.to_numeric(pd.Series([row.get("row_count")]), errors="coerce").fillna(0).iloc[0]),
            start_date=_maybe_text(row.get("start_date")),
            end_date=_maybe_text(row.get("end_date")),
            expired=_timestamp_expired(updated_at, ttl_hours=ttl_hours),
        )


def _provider_from_path(path: Path) -> str:
    name = path.stem
    if name.startswith("akshare_etf_"):
        return "akshare_etf"
    return "unknown"


def _symbol_from_path(path: Path) -> str:
    name = path.stem
    if name.startswith("akshare_etf_"):
        parts = name.split("_")
        if len(parts) >= 3:
            return parts[2]
    return name.split("_")[0]


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")


def _unlink_file(path: Path) -> int:
    try:
        path.unlink()
        return 1
    except FileNotFoundError:
        return 0


def _version_id_from_entry_path(file_path: Path | str) -> str | None:
    text = str(file_path)
    marker = "::version:"
    if marker in text:
        return text.split(marker, 1)[1]
    return None


def _timestamp_iso(value: Any) -> str:
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        return ""
    return timestamp.to_pydatetime().isoformat(timespec="seconds")


def _timestamp_expired(value: Any, *, ttl_hours: int) -> bool:
    if ttl_hours <= 0:
        return True
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        return True
    return datetime.now() - timestamp.to_pydatetime() > timedelta(hours=ttl_hours)


def _maybe_text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    text = str(value).strip()
    return text or None
