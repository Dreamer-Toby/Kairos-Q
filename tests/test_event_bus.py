from __future__ import annotations

from src.data.realtime import EventBus, EventType


def test_event_bus_publish_to_subscriber() -> None:
    bus = EventBus()
    received = []
    bus.subscribe(EventType.QUOTE_UPDATE, lambda event: received.append(event.payload))

    event = bus.publish(EventType.QUOTE_UPDATE, {"symbol": "510300"})

    assert event.event_type == "QUOTE_UPDATE"
    assert received == [{"symbol": "510300"}]


def test_event_bus_supports_multiple_subscribers() -> None:
    bus = EventBus()
    received_a = []
    received_b = []
    bus.subscribe(EventType.BAR_COMPLETE, lambda event: received_a.append(event.payload))
    bus.subscribe(EventType.BAR_COMPLETE, lambda event: received_b.append(event.payload))

    bus.publish(EventType.BAR_COMPLETE, {"bar": 1})

    assert received_a == [{"bar": 1}]
    assert received_b == [{"bar": 1}]


def test_event_bus_unknown_event_type_does_not_crash() -> None:
    bus = EventBus()

    event = bus.publish("UNKNOWN_EVENT", {"ok": True})

    assert event.event_type == "UNKNOWN_EVENT"


def test_event_bus_unsubscribe() -> None:
    bus = EventBus()
    received = []

    def callback(event):
        received.append(event.payload)

    bus.subscribe(EventType.RISK_ALERT, callback)
    bus.unsubscribe(EventType.RISK_ALERT, callback)
    bus.publish(EventType.RISK_ALERT, {"risk": "daily_loss"})

    assert received == []
