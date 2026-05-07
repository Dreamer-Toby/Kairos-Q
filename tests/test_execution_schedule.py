from __future__ import annotations

from datetime import datetime

from src.broker import SimulatedBroker, TWAPAlgo
from src.data.realtime import Quote
from src.oms import Order


class DummyProvider:
    def __init__(self, quote: Quote | None) -> None:
        self.quote = quote

    def get_snapshot(self, symbol: str):
        return self.quote if self.quote and self.quote.symbol == symbol else None


class DummyAudit:
    def __init__(self) -> None:
        self.events = []

    def log_event(self, event_type, payload):
        self.events.append((event_type, payload))


def _quote(price: float) -> Quote:
    return Quote(
        symbol="510300",
        timestamp=datetime(2024, 1, 2, 10, 0),
        last_price=price,
        open=price,
        high=price,
        low=price,
        pre_close=price,
        volume=100,
        amount=price * 100,
    )


def test_twap_schedule_execution_submits_child_orders() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=4, price=4.0)
    broker = SimulatedBroker(initial_cash=10000, fill_ratio=1.0)

    records = TWAPAlgo(slices=2, start_time=datetime(2024, 1, 2, 10, 0)).schedule_execution(order, DummyProvider(_quote(4.2)), broker)

    assert len(records) == 2
    assert len(broker.get_trades()) == 2
    assert all(record["price"] == 4.2 for record in records)


def test_twap_schedule_execution_stops_when_snapshot_missing() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=4, price=4.0)
    broker = SimulatedBroker(initial_cash=10000)

    records = TWAPAlgo(slices=2, start_time=datetime(2024, 1, 2, 10, 0)).schedule_execution(order, DummyProvider(None), broker)

    assert records == [
        {
            "parent_order_id": order.order_id,
            "child_index": 1,
            "symbol": "510300",
            "direction": "BUY",
            "quantity": 2.0,
            "scheduled_time": "2024-01-02T10:00:00",
            "status": "cancelled",
            "reason": "missing_realtime_quote",
        }
    ]
    assert broker.get_trades() == []


def test_twap_schedule_execution_records_audit() -> None:
    audit = DummyAudit()
    order = Order(symbol="510300", direction="BUY", quantity=2, price=4.0)
    broker = SimulatedBroker(initial_cash=10000)

    TWAPAlgo(slices=1, start_time=datetime(2024, 1, 2, 10, 0), audit_logger=audit).schedule_execution(order, DummyProvider(_quote(4.2)), broker)

    assert any(event_type == "execution_algo_child_submitted" for event_type, _ in audit.events)
