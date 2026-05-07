from __future__ import annotations

from src.oms import KillSwitch, Order, OrderManager, OrderStatus


class DummyNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, level: str, title: str, message: str, channel: str | None = None):
        self.sent.append((level, title, message))
        return {"level": level, "title": title, "message": message}


def test_kill_switch_activate_and_deactivate(tmp_path) -> None:
    notifier = DummyNotifier()
    switch = KillSwitch(path=tmp_path / "kill.json", notification_manager=notifier)

    switch.activate("test")
    assert switch.is_active()
    switch.deactivate(reason="ok")

    assert not switch.is_active()
    assert notifier.sent[0][0] == "CRITICAL"


def test_kill_switch_state_persists(tmp_path) -> None:
    path = tmp_path / "kill.json"
    KillSwitch(path=path, notification_manager=DummyNotifier()).activate("persist")

    loaded = KillSwitch(path=path, notification_manager=DummyNotifier())

    assert loaded.is_active()
    assert loaded.to_dict()["reason"] == "persist"


def test_order_manager_rejects_new_orders_when_kill_switch_active(tmp_path) -> None:
    switch = KillSwitch(path=tmp_path / "kill.json", notification_manager=DummyNotifier())
    switch.activate("stop")
    manager = OrderManager(kill_switch=switch)

    order = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    assert order.status == OrderStatus.REJECTED
    assert order.reject_reason == "kill_switch_active"


def test_kill_switch_activation_cancels_active_orders(tmp_path) -> None:
    switch = KillSwitch(path=tmp_path / "kill.json", notification_manager=DummyNotifier())
    manager = OrderManager(kill_switch=switch, auto_fill=False)
    active = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    switch.activate("cancel active", order_manager=manager)

    assert manager.get_order(active.order_id).status == OrderStatus.CANCELLED
    assert manager.get_order(active.order_id).cancel_reason == "kill_switch_active"
