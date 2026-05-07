from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Mapping
from uuid import uuid4


def _now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _coerce_enum(enum_cls: type[Enum], value: Any) -> Any:
    if isinstance(value, enum_cls):
        return value
    return enum_cls(str(value).upper())


class OrderDirection(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"


class OrderStatus(str, Enum):
    CREATED = "CREATED"
    PENDING_RISK = "PENDING_RISK"
    APPROVED = "APPROVED"
    SUBMITTED = "SUBMITTED"
    UNKNOWN = "UNKNOWN"
    PARTIAL_FILL = "PARTIAL_FILL"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


ACTIVE_STATUSES = {
    OrderStatus.CREATED,
    OrderStatus.PENDING_RISK,
    OrderStatus.APPROVED,
    OrderStatus.SUBMITTED,
    OrderStatus.UNKNOWN,
    OrderStatus.PARTIAL_FILL,
}


_ALLOWED_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.CREATED: {OrderStatus.PENDING_RISK, OrderStatus.REJECTED, OrderStatus.CANCELLED},
    OrderStatus.PENDING_RISK: {OrderStatus.APPROVED, OrderStatus.REJECTED, OrderStatus.CANCELLED},
    OrderStatus.APPROVED: {OrderStatus.SUBMITTED, OrderStatus.CANCELLED},
    OrderStatus.SUBMITTED: {OrderStatus.UNKNOWN, OrderStatus.PARTIAL_FILL, OrderStatus.FILLED, OrderStatus.CANCELLED},
    OrderStatus.UNKNOWN: {OrderStatus.CANCELLED, OrderStatus.REJECTED, OrderStatus.FILLED, OrderStatus.PARTIAL_FILL},
    OrderStatus.PARTIAL_FILL: {OrderStatus.FILLED, OrderStatus.CANCELLED},
    OrderStatus.FILLED: set(),
    OrderStatus.REJECTED: set(),
    OrderStatus.CANCELLED: set(),
}


@dataclass
class Order:
    symbol: str
    direction: OrderDirection | str
    quantity: float
    order_type: OrderType | str = OrderType.MARKET
    price: float | None = None
    asset_type: str = "etf"
    order_id: str = field(default_factory=lambda: f"ord_{uuid4().hex[:12]}")
    status: OrderStatus | str = OrderStatus.CREATED
    created_at: str = field(default_factory=_now_text)
    submitted_at: str | None = None
    filled_at: str | None = None
    cancelled_at: str | None = None
    filled_quantity: float = 0.0
    filled_price: float | None = None
    commission: float = 0.0
    slippage: float = 0.0
    reject_reason: str | None = None
    cancel_reason: str | None = None
    source: str = "strategy_signal"
    retry_count: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.direction = _coerce_enum(OrderDirection, self.direction)
        self.order_type = _coerce_enum(OrderType, self.order_type)
        self.status = _coerce_enum(OrderStatus, self.status)
        self.quantity = float(self.quantity)
        if self.price is not None:
            self.price = float(self.price)
        self.filled_quantity = float(self.filled_quantity)
        if self.filled_price is not None:
            self.filled_price = float(self.filled_price)
        self.commission = float(self.commission)
        self.slippage = float(self.slippage)

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def side(self) -> str:
        return "buy" if self.direction == OrderDirection.BUY else "sell"

    @property
    def signed_quantity(self) -> float:
        return self.quantity if self.direction == OrderDirection.BUY else -self.quantity

    @property
    def notional(self) -> float:
        return abs(float(self.quantity) * float(self.price or 0.0))

    def transition(self, status: OrderStatus | str, **updates: Any) -> "Order":
        next_status = _coerce_enum(OrderStatus, status)
        if next_status not in _ALLOWED_TRANSITIONS[self.status]:
            raise ValueError(f"Invalid order transition: {self.status.value} -> {next_status.value}")
        self.status = next_status
        for key, value in updates.items():
            if hasattr(self, key):
                setattr(self, key, value)
        return self

    def mark_pending_risk(self) -> "Order":
        return self.transition(OrderStatus.PENDING_RISK)

    def mark_approved(self) -> "Order":
        return self.transition(OrderStatus.APPROVED)

    def mark_submitted(self) -> "Order":
        return self.transition(OrderStatus.SUBMITTED, submitted_at=_now_text())

    def mark_partial_fill(self, *, filled_quantity: float, filled_price: float, commission: float = 0.0, slippage: float = 0.0) -> "Order":
        return self.transition(
            OrderStatus.PARTIAL_FILL,
            filled_quantity=float(filled_quantity),
            filled_price=float(filled_price),
            commission=float(commission),
            slippage=float(slippage),
        )

    def mark_filled(self, *, filled_quantity: float | None = None, filled_price: float | None = None, commission: float = 0.0, slippage: float = 0.0) -> "Order":
        return self.transition(
            OrderStatus.FILLED,
            filled_at=_now_text(),
            filled_quantity=float(self.quantity if filled_quantity is None else filled_quantity),
            filled_price=float(self.price if filled_price is None else filled_price or 0.0),
            commission=float(commission),
            slippage=float(slippage),
        )

    def mark_rejected(self, reason: str) -> "Order":
        if self.status == OrderStatus.CREATED:
            self.transition(OrderStatus.PENDING_RISK)
        return self.transition(OrderStatus.REJECTED, reject_reason=str(reason))

    def mark_cancelled(self, reason: str) -> "Order":
        if not self.is_active:
            raise ValueError(f"Cannot cancel inactive order: {self.status.value}")
        return self.transition(OrderStatus.CANCELLED, cancelled_at=_now_text(), cancel_reason=str(reason))

    def reset_for_retry(self) -> "Order":
        if self.status != OrderStatus.REJECTED:
            raise ValueError("Only rejected orders can be retried")
        self.status = OrderStatus.CREATED
        self.reject_reason = None
        self.retry_count += 1
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "symbol": self.symbol,
            "direction": self.direction.value,
            "quantity": float(self.quantity),
            "order_type": self.order_type.value,
            "price": self.price,
            "asset_type": self.asset_type,
            "status": self.status.value,
            "created_at": self.created_at,
            "submitted_at": self.submitted_at,
            "filled_at": self.filled_at,
            "cancelled_at": self.cancelled_at,
            "filled_quantity": float(self.filled_quantity),
            "filled_price": self.filled_price,
            "commission": float(self.commission),
            "slippage": float(self.slippage),
            "reject_reason": self.reject_reason,
            "cancel_reason": self.cancel_reason,
            "source": self.source,
            "retry_count": int(self.retry_count),
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "Order":
        return cls(
            order_id=str(payload.get("order_id") or f"ord_{uuid4().hex[:12]}"),
            symbol=str(payload["symbol"]),
            direction=payload.get("direction", OrderDirection.BUY),
            quantity=float(payload.get("quantity", 0.0)),
            order_type=payload.get("order_type", OrderType.MARKET),
            price=payload.get("price"),
            asset_type=str(payload.get("asset_type", "etf")),
            status=payload.get("status", OrderStatus.CREATED),
            created_at=str(payload.get("created_at") or _now_text()),
            submitted_at=payload.get("submitted_at"),
            filled_at=payload.get("filled_at"),
            cancelled_at=payload.get("cancelled_at"),
            filled_quantity=float(payload.get("filled_quantity", 0.0) or 0.0),
            filled_price=payload.get("filled_price"),
            commission=float(payload.get("commission", 0.0) or 0.0),
            slippage=float(payload.get("slippage", 0.0) or 0.0),
            reject_reason=payload.get("reject_reason"),
            cancel_reason=payload.get("cancel_reason"),
            source=str(payload.get("source", "strategy_signal")),
            retry_count=int(payload.get("retry_count", 0) or 0),
            metadata=dict(payload.get("metadata") or {}),
        )
