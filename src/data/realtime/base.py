from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Callable

from src.data.realtime.quote import Quote


class RealtimeDataProvider(ABC):
    """Standard interface for polling or streaming intraday quote providers."""

    @abstractmethod
    def subscribe(self, symbols: list[str]) -> None:
        """Subscribe symbols for quote updates."""

    @abstractmethod
    def unsubscribe(self, symbols: list[str]) -> None:
        """Remove symbols from the subscription list."""

    @abstractmethod
    def get_snapshot(self, symbol: str) -> Quote | None:
        """Return the latest quote for a subscribed symbol."""

    @abstractmethod
    def get_all_snapshots(self) -> dict[str, Quote]:
        """Return latest quotes for all subscribed symbols."""

    @abstractmethod
    def start(self) -> None:
        """Start quote polling or streaming."""

    @abstractmethod
    def stop(self) -> None:
        """Stop quote polling or streaming."""

    @abstractmethod
    def is_running(self) -> bool:
        """Return whether the provider is actively polling or streaming."""

    @abstractmethod
    def on_quote(self, callback: Callable[[Quote], None]) -> None:
        """Register a synchronous callback for each quote update."""
