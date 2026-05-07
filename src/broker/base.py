from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any


class BrokerOrderStatus(str, Enum):
    ACCEPTED = "ACCEPTED"
    SUBMITTED = "SUBMITTED"
    PARTIAL_FILL = "PARTIAL_FILL"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


@dataclass(frozen=True)
class OrderAck:
    broker_order_id: str
    status: BrokerOrderStatus
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "broker_order_id": self.broker_order_id,
            "status": self.status.value,
            "message": self.message,
        }


@dataclass(frozen=True)
class Position:
    symbol: str
    quantity: float
    avg_cost: float
    market_value: float
    unrealized_pnl: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "quantity": float(self.quantity),
            "avg_cost": float(self.avg_cost),
            "market_value": float(self.market_value),
            "unrealized_pnl": float(self.unrealized_pnl),
        }


@dataclass(frozen=True)
class AccountBalance:
    total_asset: float
    cash: float
    frozen_cash: float
    market_value: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_asset": float(self.total_asset),
            "cash": float(self.cash),
            "frozen_cash": float(self.frozen_cash),
            "market_value": float(self.market_value),
        }


@dataclass(frozen=True)
class Trade:
    trade_id: str
    order_id: str
    symbol: str
    direction: str
    quantity: float
    price: float
    commission: float = 0.0
    timestamp: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_id": self.trade_id,
            "order_id": self.order_id,
            "symbol": self.symbol,
            "direction": self.direction,
            "quantity": float(self.quantity),
            "price": float(self.price),
            "commission": float(self.commission),
            "timestamp": self.timestamp,
        }


class BrokerAdapter(ABC):
    broker_id = "base"

    @abstractmethod
    def connect(self) -> bool:
        """Connect to broker backend."""

    @abstractmethod
    def disconnect(self) -> None:
        """Disconnect from broker backend."""

    @abstractmethod
    def submit_order(self, order: Any) -> OrderAck:
        """Submit an OMS order to the broker."""

    @abstractmethod
    def cancel_order(self, broker_order_id: str) -> bool:
        """Cancel a broker-side order."""

    @abstractmethod
    def query_order(self, broker_order_id: str) -> BrokerOrderStatus:
        """Query broker-side order status."""

    @abstractmethod
    def get_positions(self) -> dict[str, Position]:
        """Return current broker positions."""

    @abstractmethod
    def get_balance(self) -> AccountBalance:
        """Return broker account balance."""

    @abstractmethod
    def get_trades(self, date: Any | None = None) -> list[Trade]:
        """Return trades for a date."""


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")
