from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable


class EventType(str, Enum):
    QUOTE_UPDATE = "QUOTE_UPDATE"
    BAR_COMPLETE = "BAR_COMPLETE"
    RISK_ALERT = "RISK_ALERT"
    ORDER_STATUS_CHANGE = "ORDER_STATUS_CHANGE"


@dataclass(frozen=True)
class Event:
    event_type: str
    payload: Any
    timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_type": self.event_type,
            "payload": self.payload,
            "timestamp": self.timestamp.isoformat(timespec="seconds"),
        }


class EventBus:
    """Synchronous intraday event dispatcher."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[Event], None]]] = {}

    def subscribe(self, event_type: EventType | str, callback: Callable[[Event], None]) -> None:
        key = _event_key(event_type)
        self._subscribers.setdefault(key, []).append(callback)

    def unsubscribe(self, event_type: EventType | str, callback: Callable[[Event], None]) -> None:
        key = _event_key(event_type)
        callbacks = self._subscribers.get(key, [])
        self._subscribers[key] = [item for item in callbacks if item is not callback]

    def publish(self, event_type: EventType | str, payload: Any = None) -> Event:
        event = Event(event_type=_event_key(event_type), payload=payload)
        for callback in list(self._subscribers.get(event.event_type, [])):
            callback(event)
        return event


def _event_key(event_type: EventType | str) -> str:
    if isinstance(event_type, EventType):
        return event_type.value
    return str(event_type)
