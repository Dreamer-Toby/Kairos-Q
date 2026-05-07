from __future__ import annotations

from src.oms import Order, OrderBook, OrderStatus
from src.recovery import CheckpointManager, RecoveryManager


class DummyNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, level: str, title: str, message: str, channel: str | None = None):
        self.sent.append((level, title, message))
        return {"level": level, "title": title, "message": message}


def test_recovery_detects_clean_shutdown(tmp_path) -> None:
    manager = RecoveryManager(checkpoint_manager=CheckpointManager(tmp_path / "cp"), lock_path=tmp_path / "runtime.lock")

    assert not manager.was_abnormal_shutdown()
    result = manager.recover()

    assert not result.abnormal_shutdown


def test_recovery_detects_abnormal_shutdown(tmp_path) -> None:
    manager = RecoveryManager(checkpoint_manager=CheckpointManager(tmp_path / "cp"), lock_path=tmp_path / "runtime.lock")

    manager.mark_startup()

    assert manager.was_abnormal_shutdown()


def test_recovery_marks_submitted_orders_unknown(tmp_path) -> None:
    checkpoints = CheckpointManager(tmp_path / "cp")
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)
    order.mark_pending_risk().mark_approved().mark_submitted()
    checkpoints.write_checkpoint("oms_order_book", {"orders": [order.to_dict()]})
    manager = RecoveryManager(checkpoint_manager=checkpoints, lock_path=tmp_path / "runtime.lock", notification_manager=DummyNotifier())
    manager.mark_startup()

    result = manager.recover()

    recovered_order = result.order_book.all_orders()[0]
    assert recovered_order.status == OrderStatus.UNKNOWN
    assert "manual_confirmation" in recovered_order.metadata["recovery_note"]


def test_recovery_does_not_resubmit_orders(tmp_path) -> None:
    checkpoints = CheckpointManager(tmp_path / "cp")
    book = OrderBook()
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)
    book.add(order)
    checkpoints.write_checkpoint("oms_order_book", {"orders": [item.to_dict() for item in book.all_orders()]})
    manager = RecoveryManager(checkpoint_manager=checkpoints, lock_path=tmp_path / "runtime.lock", notification_manager=DummyNotifier())
    manager.mark_startup()

    result = manager.recover()

    assert len(result.order_book.all_orders()) == 1
    assert result.order_book.all_orders()[0].filled_quantity == 0


def test_recovery_sends_warning_on_abnormal_shutdown(tmp_path) -> None:
    notifier = DummyNotifier()
    checkpoints = CheckpointManager(tmp_path / "cp")
    checkpoints.write_checkpoint("paper_trading", {"session_id": "s1"})
    manager = RecoveryManager(checkpoint_manager=checkpoints, lock_path=tmp_path / "runtime.lock", notification_manager=notifier)
    manager.mark_startup()

    result = manager.recover()

    assert result.abnormal_shutdown
    assert notifier.sent[0][0] == "WARNING"
    assert "paper_trading" in result.recovered_modules
