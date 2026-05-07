from __future__ import annotations

from typing import Any, Type

from src.data.realtime.akshare_realtime import AKShareRealtimeProvider
from src.data.realtime.base import RealtimeDataProvider


class RealtimeProviderRegistry:
    def __init__(self) -> None:
        self._providers: dict[str, Type[RealtimeDataProvider]] = {}

    def register(self, provider_id: str, provider_class: Type[RealtimeDataProvider]) -> None:
        self._providers[str(provider_id)] = provider_class

    def get_provider(self, provider_id: str, **kwargs: Any) -> RealtimeDataProvider:
        if provider_id not in self._providers:
            raise KeyError(f"Unknown realtime data provider: {provider_id}")
        return self._providers[provider_id](**kwargs)

    def list_all(self) -> list[str]:
        return sorted(self._providers)


def default_registry() -> RealtimeProviderRegistry:
    registry = RealtimeProviderRegistry()
    registry.register(AKShareRealtimeProvider.provider_id, AKShareRealtimeProvider)
    return registry
