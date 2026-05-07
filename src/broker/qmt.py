from __future__ import annotations

from typing import Any

from src.broker.base import AccountBalance, BrokerAdapter, BrokerOrderStatus, OrderAck


class QMTBrokerAdapter(BrokerAdapter):
    """Placeholder for a future QMT integration.

    This phase intentionally does not connect to any real broker SDK.
    """

    broker_id = "qmt_placeholder"

    def connect(self) -> bool:
        raise NotImplementedError("QMT adapter is reserved for a later phase")

    def disconnect(self) -> None:
        raise NotImplementedError("QMT adapter is reserved for a later phase")

    def submit_order(self, order: Any) -> OrderAck:
        raise NotImplementedError("QMT adapter is reserved for a later phase")

    def cancel_order(self, broker_order_id: str) -> bool:
        raise NotImplementedError("QMT adapter is reserved for a later phase")

    def query_order(self, broker_order_id: str) -> BrokerOrderStatus:
        raise NotImplementedError("QMT adapter is reserved for a later phase")

    def get_positions(self) -> dict:
        raise NotImplementedError("QMT adapter is reserved for a later phase")

    def get_balance(self) -> AccountBalance:
        raise NotImplementedError("QMT adapter is reserved for a later phase")

    def get_trades(self, date: Any | None = None) -> list:
        raise NotImplementedError("QMT adapter is reserved for a later phase")
