from __future__ import annotations

from src.broker import BrokerAdapter, BrokerOrderStatus, SimulatedBroker, default_registry
from src.oms import KillSwitch, Order, OrderManager, OrderStatus


class DummyNotifier:
    def send(self, level: str, title: str, message: str, channel: str | None = None):
        return {"level": level, "title": title, "message": message}


def test_broker_adapter_interface_is_abstract() -> None:
    assert hasattr(BrokerAdapter, "submit_order")
    assert hasattr(BrokerAdapter, "get_positions")


def test_default_broker_registry_returns_simulated_adapter() -> None:
    adapter = default_registry().get_adapter("simulated", initial_cash=10_000)

    assert isinstance(adapter, SimulatedBroker)
    assert "simulated" in default_registry().list_all()


def test_simulated_broker_connect_and_disconnect() -> None:
    broker = SimulatedBroker()

    assert broker.connect()
    broker.disconnect()
    assert not broker.connected


def test_simulated_broker_submit_order_fills_and_updates_balance() -> None:
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"510300": 4.0})
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)

    ack = broker.submit_order(order)

    assert ack.status == BrokerOrderStatus.FILLED
    assert broker.get_positions()["510300"].quantity == 100
    assert broker.get_balance().cash == 9_600


def test_simulated_broker_sell_reduces_position() -> None:
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"510300": 4.0})
    broker.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    broker.submit_order(Order(symbol="510300", direction="SELL", quantity=50, price=5.0))

    assert broker.get_positions()["510300"].quantity == 50
    assert broker.get_balance().cash == 9_850


def test_simulated_broker_cancel_submitted_order() -> None:
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"510300": 4.0}, fill_ratio=0.0)
    ack = broker.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    assert broker.cancel_order(ack.broker_order_id)
    assert broker.query_order(ack.broker_order_id) == BrokerOrderStatus.CANCELLED


def test_simulated_broker_partial_fill() -> None:
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"510300": 4.0}, fill_ratio=0.5)
    ack = broker.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    assert ack.status == BrokerOrderStatus.PARTIAL_FILL
    assert broker.get_positions()["510300"].quantity == 50


def test_simulated_broker_get_trades_by_date() -> None:
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"510300": 4.0})
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)

    broker.submit_order(order)

    trades = broker.get_trades()
    assert trades[0].order_id == order.order_id
    assert broker.get_trades(trades[0].timestamp[:10])


def test_order_manager_submits_through_broker_adapter(tmp_path) -> None:
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"510300": 4.0})
    manager = OrderManager(
        kill_switch=KillSwitch(path=tmp_path / "kill.json", notification_manager=DummyNotifier()),
        broker_adapter=broker,
    )

    order = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    assert order.status == OrderStatus.FILLED
    assert order.metadata["broker_order_id"].startswith("sim_")
    assert broker.get_positions()["510300"].quantity == 100


def test_order_manager_supports_broker_partial_fill(tmp_path) -> None:
    broker = SimulatedBroker(initial_cash=10_000, market_prices={"510300": 4.0}, fill_ratio=0.5)
    manager = OrderManager(
        kill_switch=KillSwitch(path=tmp_path / "kill.json", notification_manager=DummyNotifier()),
        broker_adapter=broker,
    )

    order = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    assert order.status == OrderStatus.PARTIAL_FILL
    assert order.filled_quantity == 50
