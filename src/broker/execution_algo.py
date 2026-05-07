from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from src.broker.base import OrderAck
from src.logging import AuditLogger
from src.oms.order import Order, OrderType


@dataclass(frozen=True)
class ChildOrderPlan:
    parent_order_id: str
    child_index: int
    symbol: str
    direction: str
    quantity: float
    scheduled_time: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "parent_order_id": self.parent_order_id,
            "child_index": int(self.child_index),
            "symbol": self.symbol,
            "direction": self.direction,
            "quantity": float(self.quantity),
            "scheduled_time": self.scheduled_time,
        }


class ExecutionAlgo(ABC):
    @abstractmethod
    def split(self, order: Order) -> list[ChildOrderPlan]:
        """Create child order plans from a parent order."""


class TWAPAlgo(ExecutionAlgo):
    def __init__(self, *, slices: int = 4, interval_minutes: int = 15, start_time: datetime | None = None, audit_logger: AuditLogger | None = None) -> None:
        if int(slices) <= 0:
            raise ValueError("slices must be positive")
        self.slices = int(slices)
        self.interval_minutes = int(interval_minutes)
        self.start_time = start_time or datetime.now()
        self.audit_logger = audit_logger

    def split(self, order: Order) -> list[ChildOrderPlan]:
        if order.quantity <= 0:
            raise ValueError("order quantity must be positive")
        slice_count = min(self.slices, max(int(order.quantity), 1))
        base = int(order.quantity // slice_count)
        remainder = int(order.quantity - base * slice_count)
        plans: list[ChildOrderPlan] = []
        for index in range(slice_count):
            quantity = base + (1 if index < remainder else 0)
            if quantity <= 0:
                continue
            scheduled = self.start_time + timedelta(minutes=self.interval_minutes * index)
            plans.append(
                ChildOrderPlan(
                    parent_order_id=order.order_id,
                    child_index=index + 1,
                    symbol=order.symbol,
                    direction=order.direction.value,
                    quantity=float(quantity),
                    scheduled_time=scheduled.isoformat(timespec="seconds"),
                )
            )
        if self.audit_logger is not None:
            self.audit_logger.log_event("execution_algo_twap_plan", {"parent_order_id": order.order_id, "children": [item.to_dict() for item in plans]})
        return plans

    def schedule_execution(self, order: Order, realtime_provider: Any, broker_adapter: Any) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for plan in self.split(order):
            quote = realtime_provider.get_snapshot(plan.symbol)
            price = float(getattr(quote, "last_price", 0.0) or 0.0) if quote is not None else 0.0
            if price <= 0:
                record = {**plan.to_dict(), "status": "cancelled", "reason": "missing_realtime_quote"}
                records.append(record)
                break
            child = Order(
                symbol=plan.symbol,
                direction=plan.direction,
                quantity=plan.quantity,
                order_type=OrderType.MARKET,
                price=price,
                asset_type=order.asset_type,
                source=order.source,
                metadata={"parent_order_id": order.order_id, "child_index": plan.child_index, "scheduled_time": plan.scheduled_time},
            )
            ack: OrderAck = broker_adapter.submit_order(child)
            record = {
                **plan.to_dict(),
                "child_order_id": child.order_id,
                "price": price,
                "broker_ack": ack.to_dict(),
                "status": ack.status.value,
            }
            records.append(record)
            if self.audit_logger is not None:
                self.audit_logger.log_event("execution_algo_child_submitted", record)
        if self.audit_logger is not None:
            self.audit_logger.log_event("execution_algo_twap_schedule", {"parent_order_id": order.order_id, "records": records})
        return records


class VWAPAlgo(ExecutionAlgo):
    """Interface placeholder for future volume-profile based slicing."""

    def split(self, order: Order) -> list[ChildOrderPlan]:
        raise NotImplementedError("VWAPAlgo is reserved for a later phase")
