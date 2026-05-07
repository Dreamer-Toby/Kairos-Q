from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from src.data.db import MarketDB


def _frame(close_offset: float = 0.0) -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "open": [10.0, 11.0, 12.0],
            "high": [11.0, 12.0, 13.0],
            "low": [9.0, 10.0, 11.0],
            "close": [10.5 + close_offset, 11.5 + close_offset, 12.5 + close_offset],
            "volume": [1000, 1100, 1200],
            "amount": [10000, 12100, 14400],
        },
        index=pd.date_range("2024-01-02", periods=3, freq="D"),
    )
    frame.index.name = "date"
    return frame


def test_market_db_writes_and_loads_history(tmp_path: Path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    db.upsert_frame(_frame(), symbol="510300", provider="akshare_etf", adjust="qfq")

    loaded = db.load_history("510300", "akshare_etf", "qfq", "2024-01-02", "2024-01-04")

    assert loaded is not None
    assert len(loaded) == 3
    assert float(loaded.iloc[-1]["close"]) == 12.5


def test_market_db_returns_none_when_requested_range_not_covered(tmp_path: Path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    db.upsert_frame(_frame(), symbol="510300", provider="akshare_etf", adjust="qfq")

    loaded = db.load_history("510300", "akshare_etf", "qfq", "2024-01-01", "2024-01-04")

    assert loaded is None


def test_market_db_records_data_versions(tmp_path: Path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    db.upsert_frame(_frame(), symbol="510300", provider="akshare_etf", adjust="qfq")

    versions = db.list_versions()

    assert len(versions) == 1
    row = versions.iloc[0]
    assert row["symbol"] == "510300"
    assert row["provider"] == "akshare_etf"
    assert row["row_count"] == 3
    assert row["start_date"] == "2024-01-02"
    assert row["end_date"] == "2024-01-04"
    assert isinstance(row["checksum"], str)


def test_market_db_uses_latest_version_when_data_changes(tmp_path: Path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    db.upsert_frame(_frame(close_offset=0), symbol="510300", provider="akshare_etf", adjust="qfq", fetched_at=datetime(2024, 1, 1))
    db.upsert_frame(_frame(close_offset=10), symbol="510300", provider="akshare_etf", adjust="qfq", fetched_at=datetime(2024, 1, 2))

    loaded = db.load_history("510300", "akshare_etf", "qfq", "2024-01-02", "2024-01-04")

    assert loaded is not None
    assert float(loaded.iloc[-1]["close"]) == 22.5
    assert len(db.list_versions()) == 2


def test_market_db_clear_symbol_deletes_symbol_versions(tmp_path: Path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    db.upsert_frame(_frame(), symbol="510300", provider="akshare_etf", adjust="qfq")
    db.upsert_frame(_frame(), symbol="510500", provider="akshare_etf", adjust="qfq")

    deleted = db.delete_symbol("510300")

    versions = db.list_versions()
    assert deleted == 1
    assert versions["symbol"].tolist() == ["510500"]
    assert db.load_history("510300", "akshare_etf", "qfq", "2024-01-02", "2024-01-04") is None


def test_market_db_clear_expired_uses_updated_at_ttl(tmp_path: Path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    now = datetime.now()
    db.upsert_frame(_frame(), symbol="510300", provider="akshare_etf", adjust="qfq", fetched_at=now)
    db.upsert_frame(_frame(), symbol="510500", provider="akshare_etf", adjust="qfq", fetched_at=now - timedelta(hours=48))

    deleted = db.delete_expired(ttl_hours=24)

    assert deleted == 1
    assert db.list_versions()["symbol"].tolist() == ["510300"]


def test_market_db_clear_all_removes_versions_and_rows(tmp_path: Path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    db.upsert_frame(_frame(), symbol="510300", provider="akshare_etf", adjust="qfq")
    db.upsert_frame(_frame(), symbol="510500", provider="akshare_etf", adjust="qfq")

    deleted = db.delete_all()

    assert deleted == 2
    assert db.list_versions().empty
