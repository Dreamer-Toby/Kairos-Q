from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from src.data.cache_manager import CacheManager
from src.data.db import MarketDB


def _market_frame(rows: int = 2) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "open": range(10, 10 + rows),
            "high": range(11, 11 + rows),
            "low": range(9, 9 + rows),
            "close": range(10, 10 + rows),
            "volume": range(1000, 1000 + rows),
            "amount": range(10000, 10000 + rows),
        },
        index=pd.date_range("2024-01-02", periods=rows, freq="D"),
    )
    frame.index.name = "date"
    return frame


def _write_legacy_cache_csv(path: Path, rows: int = 2) -> None:
    frame = _market_frame(rows).reset_index()
    frame.to_csv(path, index=False, encoding="utf-8-sig")


def _seed_version(tmp_path: Path, symbol: str, *, fetched_at: datetime | None = None) -> None:
    MarketDB(tmp_path / "market.duckdb").upsert_frame(
        _market_frame(),
        symbol=symbol,
        provider="akshare_etf",
        adjust="qfq",
        fetched_at=fetched_at,
    )


def test_build_index_empty_directory_returns_empty_index(tmp_path: Path) -> None:
    index = CacheManager(tmp_path).build_index()

    assert index.entries == []
    assert index.total_files == 0
    assert index.total_size_bytes == 0
    assert index.warnings == []


def test_build_index_migrates_legacy_csv_cache_metadata(tmp_path: Path) -> None:
    cache_file = tmp_path / "akshare_etf_510300_20240101_20240131_qfq.csv"
    _write_legacy_cache_csv(cache_file, rows=3)

    index = CacheManager(tmp_path).build_index(ttl_hours=24)

    assert (tmp_path / "market.duckdb").exists()
    assert index.total_files == 1
    entry = index.entries[0]
    assert entry.symbol == "510300"
    assert entry.provider == "akshare_etf"
    assert entry.rows == 3
    assert entry.start_date == "2024-01-02"
    assert entry.end_date == "2024-01-04"
    assert entry.file_size_bytes > 0
    assert entry.expired is False
    assert "migrated_legacy_cache_files:1" in index.warnings


def test_build_index_records_warning_for_corrupt_legacy_csv(tmp_path: Path) -> None:
    cache_file = tmp_path / "akshare_etf_510500_20240101_20240131_qfq.csv"
    cache_file.write_bytes(b"\xff\xfe\x00bad csv")

    index = CacheManager(tmp_path).build_index()

    assert index.total_files == 0
    assert index.warnings
    assert "akshare_etf_510500" in index.warnings[0]


def test_is_expired_detects_new_and_old_duckdb_versions(tmp_path: Path) -> None:
    now = datetime.now()
    _seed_version(tmp_path, "510300", fetched_at=now)
    _seed_version(tmp_path, "510500", fetched_at=now - timedelta(hours=48))
    manager = CacheManager(tmp_path)
    entries = {entry.symbol: entry for entry in manager.build_index(ttl_hours=24).entries}

    assert manager.is_expired(entries["510300"].file_path, ttl_hours=24) is False
    assert manager.is_expired(entries["510500"].file_path, ttl_hours=24) is True


def test_clear_symbol_deletes_only_matching_duckdb_versions(tmp_path: Path) -> None:
    _seed_version(tmp_path, "510300")
    _seed_version(tmp_path, "510500")

    deleted = CacheManager(tmp_path).clear_symbol("510300")

    remaining = {entry.symbol for entry in CacheManager(tmp_path).build_index().entries}
    assert deleted == 1
    assert remaining == {"510500"}


def test_clear_expired_deletes_only_old_duckdb_versions(tmp_path: Path) -> None:
    now = datetime.now()
    _seed_version(tmp_path, "510300", fetched_at=now)
    _seed_version(tmp_path, "510500", fetched_at=now - timedelta(hours=48))

    deleted = CacheManager(tmp_path).clear_expired(ttl_hours=24)

    remaining = {entry.symbol for entry in CacheManager(tmp_path).build_index().entries}
    assert deleted == 1
    assert remaining == {"510300"}


def test_clear_all_deletes_all_duckdb_versions(tmp_path: Path) -> None:
    _seed_version(tmp_path, "510300")
    _seed_version(tmp_path, "510500")

    deleted = CacheManager(tmp_path).clear_all()

    assert deleted == 2
    assert CacheManager(tmp_path).build_index().total_files == 0


def test_export_index_dataframe_returns_cache_columns(tmp_path: Path) -> None:
    _seed_version(tmp_path, "510300")

    frame = CacheManager(tmp_path).export_index_dataframe()

    assert len(frame) == 1
    assert {
        "symbol",
        "provider",
        "file_path",
        "file_size_bytes",
        "created_at",
        "rows",
        "start_date",
        "end_date",
        "expired",
    }.issubset(frame.columns)
