from __future__ import annotations

from src.broker import AccountBalance, Position, ReconciliationEngine


class DummyNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, level: str, title: str, message: str, channel: str | None = None):
        self.sent.append((level, title, message))
        return {"level": level, "title": title, "message": message}


def test_reconcile_positions_all_match() -> None:
    result = ReconciliationEngine().reconcile_positions({"AAA": 100}, {"AAA": Position("AAA", 100, 10, 1000)})

    assert result.status == "ok"
    assert result.matched_symbols == ["AAA"]
    assert not result.differences


def test_reconcile_positions_quantity_mismatch() -> None:
    result = ReconciliationEngine().reconcile_positions({"AAA": 100}, {"AAA": Position("AAA", 90, 10, 900)})

    assert result.status == "mismatch"
    assert result.differences[0].reason == "quantity_mismatch"
    assert result.differences[0].difference == 10


def test_reconcile_positions_internal_only() -> None:
    result = ReconciliationEngine().reconcile_positions({"AAA": 100}, {})

    assert result.differences[0].reason == "internal_only"


def test_reconcile_positions_broker_only() -> None:
    result = ReconciliationEngine().reconcile_positions({}, {"AAA": Position("AAA", 100, 10, 1000)})

    assert result.differences[0].reason == "broker_only"


def test_reconcile_balance_within_tolerance() -> None:
    result = ReconciliationEngine(cash_tolerance=0.05).reconcile_balance(100.02, AccountBalance(100, 100, 0, 0))

    assert result.status == "ok"


def test_reconcile_balance_mismatch_sends_warning() -> None:
    notifier = DummyNotifier()
    result = ReconciliationEngine(cash_tolerance=0.01, notification_manager=notifier).reconcile_balance(
        120,
        AccountBalance(100, 100, 0, 0),
    )

    assert result.status == "mismatch"
    assert notifier.sent[0][0] == "WARNING"


def test_reconciliation_report_status() -> None:
    engine = ReconciliationEngine()
    positions = engine.reconcile_positions({"AAA": 100}, {"AAA": 100})
    balance = engine.reconcile_balance(100, AccountBalance(100, 100, 0, 0))

    report = engine.build_report(positions, balance)

    assert report["status"] == "ok"
