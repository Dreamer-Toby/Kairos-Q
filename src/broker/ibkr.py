from __future__ import annotations

from typing import Any

from src.broker.base import AccountBalance, BrokerAdapter, BrokerOrderStatus, OrderAck


class IBKRBrokerAdapter(BrokerAdapter):
    """Placeholder for a future IBKR integration."""

    broker_id = "ibkr_placeholder"

    def connect(self) -> bool:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")

    def disconnect(self) -> None:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")

    def submit_order(self, order: Any) -> OrderAck:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")

    def cancel_order(self, broker_order_id: str) -> bool:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")

    def query_order(self, broker_order_id: str) -> BrokerOrderStatus:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")

    def get_positions(self) -> dict:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")

    def get_balance(self) -> AccountBalance:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")

    def get_trades(self, date: Any | None = None) -> list:
        raise NotImplementedError("IBKR adapter is reserved for a later phase")
