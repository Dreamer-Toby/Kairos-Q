from __future__ import annotations

import json
from datetime import datetime, timedelta

import pandas as pd

from src.data.signals import ExternalSignal, FileSignalIngester, SignalStore, WebhookSignalReceiver


def test_external_signal_normalizes_symbol_and_confidence() -> None:
    signal = ExternalSignal(
        date="2024-01-02",
        symbol="600000.SH",
        signal_type="sentiment",
        value=0.8,
        confidence=1.5,
        source="news_agent",
        metadata={"title": "headline"},
        created_at="2024-01-02T09:30:00",
    )

    assert signal.symbol == "600000"
    assert signal.confidence == 1.0
    assert signal.date == "2024-01-02"


def test_signal_store_writes_and_reads_signals(tmp_path) -> None:
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    signal = ExternalSignal("2024-01-02", "600000", "sentiment", 0.5, 0.8, "news_agent")

    assert store.write_signal(signal) == 1
    loaded = store.read_signals("2024-01-02", symbol="600000", signal_type="sentiment")

    assert len(loaded) == 1
    assert loaded[0].value == 0.5
    assert loaded[0].confidence == 0.8


def test_signal_store_range_and_latest_signal(tmp_path) -> None:
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    store.write_signals(
        [
            ExternalSignal("2024-01-02", "600000", "sentiment", 0.1, 1.0, "agent"),
            ExternalSignal("2024-01-03", "600000", "sentiment", 0.7, 1.0, "agent"),
            ExternalSignal("2024-01-03", "000001", "event", -0.2, 0.5, "agent"),
        ]
    )

    frame = store.read_signals_range("2024-01-02", "2024-01-03", signal_type="sentiment")
    latest = store.latest_signal("600000", signal_type="sentiment")

    assert len(frame) == 2
    assert latest is not None
    assert latest.value == 0.7


def test_signal_store_filters_by_source_and_global_signal(tmp_path) -> None:
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    store.write_signals(
        [
            ExternalSignal("2024-01-02", None, "event", -0.5, 0.9, "macro_agent"),
            ExternalSignal("2024-01-02", "600000", "event", 0.2, 0.8, "news_agent"),
        ]
    )

    loaded = store.read_signals("2024-01-02", signal_type="event", source="macro_agent")

    assert len(loaded) == 1
    assert loaded[0].symbol is None
    assert loaded[0].source == "macro_agent"


def test_signal_store_cleanup_removes_old_rows(tmp_path) -> None:
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    store.write_signal(ExternalSignal("2024-01-01", "600000", "sentiment", 0.1, 1.0, "agent"))

    store.retention_days = 1
    removed = store.cleanup(now=datetime(2024, 1, 5))

    assert removed == 1
    assert store.read_signals_range("2024-01-01", "2024-01-05").empty


def test_file_signal_ingester_imports_json(tmp_path) -> None:
    signal_path = tmp_path / "signals.json"
    signal_path.write_text(
        json.dumps({"date": "2024-01-02", "symbol": "600000", "signal_type": "sentiment", "value": 0.9, "confidence": 0.8, "source": "agent"}),
        encoding="utf-8",
    )
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    ingester = FileSignalIngester(tmp_path, store)

    assert ingester.ingest_file(signal_path) == 1
    assert len(store.read_signals("2024-01-02")) == 1


def test_file_signal_ingester_imports_csv_and_directory(tmp_path) -> None:
    csv_path = tmp_path / "signals.csv"
    pd.DataFrame(
        [
            {"date": "2024-01-02", "symbol": "600000", "signal_type": "sentiment", "value": 0.9, "confidence": 0.8, "source": "agent"},
            {"date": "2024-01-03", "symbol": "000001", "signal_type": "event", "value": -0.2, "confidence": 0.5, "source": "agent"},
        ]
    ).to_csv(csv_path, index=False)
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)

    assert FileSignalIngester(tmp_path, store).ingest_all() == 2
    assert len(store.read_signals_range("2024-01-01", "2024-01-04")) == 2


def test_webhook_signal_receiver_parses_payload(tmp_path) -> None:
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    receiver = WebhookSignalReceiver(store)

    count = receiver.receive(
        {"date": "2024-01-02", "symbol": "600000", "signal_type": "custom", "value": 1.0, "confidence": 1.0, "source": "webhook"}
    )

    assert count == 1
    assert store.latest_signal("600000") is not None
