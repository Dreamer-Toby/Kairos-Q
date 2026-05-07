from __future__ import annotations

from typing import Any, Type

from src.broker.base import BrokerAdapter
from src.broker.simulated import SimulatedBroker


class BrokerRegistry:
    def __init__(self) -> None:
        self._adapters: dict[str, Type[BrokerAdapter]] = {}

    def register(self, broker_id: str, adapter_class: Type[BrokerAdapter]) -> None:
        self._adapters[str(broker_id)] = adapter_class

    def get_adapter(self, broker_id: str, **kwargs: Any) -> BrokerAdapter:
        if broker_id not in self._adapters:
            raise KeyError(f"Unknown broker adapter: {broker_id}")
        return self._adapters[broker_id](**kwargs)

    def list_all(self) -> list[str]:
        return sorted(self._adapters)


def default_registry() -> BrokerRegistry:
    registry = BrokerRegistry()
    registry.register(SimulatedBroker.broker_id, SimulatedBroker)
    return registry
