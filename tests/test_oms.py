from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from src.oms import KillSwitch, Order, OrderBook, OrderDirection, OrderManager, OrderStatus, PreTradeChecker, PreTradeConfig


def _kill_switch(tmp_path) -> KillSwitch:
    return KillSwitch(path=tmp_path / "kill_switch.json", notification_manager=_NullNotifier())


class _NullNotifier:
    def send(self, level: str, title: str, message: str, channel: str | None = None):
        return {"level": level, "title": title, "message": message}


def test_order_defaults_and_serialization_roundtrip() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)

    loaded = Order.from_dict(order.to_dict())

    assert loaded.order_id == order.order_id
    assert loaded.direction == OrderDirection.BUY
    assert loaded.status == OrderStatus.CREATED
    assert loaded.notional == 400.0


def test_order_valid_state_flow_to_filled() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)

    order.mark_pending_risk().mark_approved().mark_submitted().mark_filled()

    assert order.status == OrderStatus.FILLED
    assert order.filled_quantity == 100
    assert order.filled_price == 4.0


def test_order_invalid_transition_raises() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)

    with pytest.raises(ValueError):
        order.mark_filled()


def test_order_manager_submit_success_auto_fills(tmp_path) -> None:
    manager = OrderManager(kill_switch=_kill_switch(tmp_path))
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)

    submitted = manager.submit_order(order)

    assert submitted.status == OrderStatus.FILLED
    assert manager.get_order(order.order_id).filled_quantity == 100


def test_order_manager_cancel_active_order(tmp_path) -> None:
    manager = OrderManager(kill_switch=_kill_switch(tmp_path), auto_fill=False)
    order = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    cancelled = manager.cancel_order(order.order_id, reason="test_cancel")

    assert cancelled.status == OrderStatus.CANCELLED
    assert cancelled.cancel_reason == "test_cancel"


def test_order_book_query_active_and_history() -> None:
    book = OrderBook()
    buy = book.add(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))
    sell = book.add(Order(symbol="510500", direction="SELL", quantity=100, price=5.0))
    sell.mark_rejected("bad")
    book.update(sell)

    assert book.query(symbol="510300") == [buy]
    assert book.query(status=OrderStatus.REJECTED) == [sell]
    assert book.active_orders() == [buy]
    assert len(book.history()) == 2


def test_order_manager_timeout_cancels_submitted_orders(tmp_path) -> None:
    manager = OrderManager(kill_switch=_kill_switch(tmp_path), auto_fill=False, timeout_seconds=10)
    order = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))
    order.submitted_at = (datetime.now() - timedelta(seconds=30)).isoformat(timespec="seconds")

    cancelled = manager.handle_timeouts()

    assert cancelled[0].status == OrderStatus.CANCELLED
    assert cancelled[0].cancel_reason == "order_timeout"


def test_order_manager_retry_rejected_order(tmp_path) -> None:
    checker = PreTradeChecker(PreTradeConfig(max_order_value=100, enable_concentration=False, enable_liquidity=False))
    manager = OrderManager(kill_switch=_kill_switch(tmp_path), pretrade_checker=checker)
    order = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    checker.config.max_order_value = 1_000
    retried = manager.retry_order(order.order_id)

    assert retried.retry_count == 1
    assert retried.status == OrderStatus.FILLED
