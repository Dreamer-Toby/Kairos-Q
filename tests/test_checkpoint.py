from __future__ import annotations

from src.oms import Order, OrderBook
from src.recovery import CheckpointManager


def test_checkpoint_write_and_read(tmp_path) -> None:
    manager = CheckpointManager(tmp_path, retention=5)

    path = manager.write_checkpoint("paper_trading", {"cash": 1000})
    checkpoint = manager.read_checkpoint(path)

    assert checkpoint.module == "paper_trading"
    assert checkpoint.state_data["cash"] == 1000


def test_checkpoint_latest_returns_newest(tmp_path) -> None:
    manager = CheckpointManager(tmp_path, retention=5)
    manager.write_checkpoint("scheduler", {"run": 1})
    manager.write_checkpoint("scheduler", {"run": 2})

    latest = manager.latest("scheduler")

    assert latest is not None
    assert latest.state_data["run"] == 2


def test_checkpoint_cleanup_keeps_recent_items(tmp_path) -> None:
    manager = CheckpointManager(tmp_path, retention=2)
    for index in range(5):
        manager.write_checkpoint("oms_order_book", {"index": index})

    assert len(manager.list_checkpoints("oms_order_book")) == 2


def test_checkpoint_supports_multiple_modules(tmp_path) -> None:
    manager = CheckpointManager(tmp_path, retention=10)
    manager.write_checkpoint("paper_trading", {"a": 1})
    manager.write_checkpoint("scheduler", {"b": 2})

    assert len(manager.list_checkpoints()) == 2
    assert manager.latest("paper_trading").state_data["a"] == 1
    assert manager.latest("scheduler").state_data["b"] == 2


def test_order_book_writes_checkpoint_on_state_change(tmp_path) -> None:
    manager = CheckpointManager(tmp_path, retention=5)
    book = OrderBook(checkpoint_manager=manager)

    book.add(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    checkpoint = manager.latest("oms_order_book")
    assert checkpoint is not None
    assert checkpoint.state_data["orders"][0]["symbol"] == "510300"
