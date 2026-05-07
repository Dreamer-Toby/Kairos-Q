from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.logging import AuditLogger
from src.oms.order import ACTIVE_STATUSES, Order, OrderDirection, OrderStatus


class OrderBook:
    """In-memory order state book with optional JSON persistence."""

    def __init__(self, orders: list[Order] | None = None, *, audit_logger: AuditLogger | None = None, checkpoint_manager: Any | None = None) -> None:
        self._orders: dict[str, Order] = {}
        self.audit_logger = audit_logger
        self.checkpoint_manager = checkpoint_manager
        for order in orders or []:
            self.add(order)

    def add(self, order: Order) -> Order:
        self._orders[order.order_id] = order
        self._audit("oms_order_added", order)
        self._checkpoint()
        return order

    def update(self, order: Order) -> Order:
        self._orders[order.order_id] = order
        self._audit("oms_order_updated", order)
        self._checkpoint()
        return order

    def get(self, order_id: str) -> Order:
        return self._orders[str(order_id)]

    def all_orders(self) -> list[Order]:
        return list(self._orders.values())

    def active_orders(self) -> list[Order]:
        return [order for order in self._orders.values() if order.status in ACTIVE_STATUSES]

    def query(
        self,
        *,
        symbol: str | None = None,
        status: OrderStatus | str | None = None,
        direction: OrderDirection | str | None = None,
    ) -> list[Order]:
        status_value = status if isinstance(status, OrderStatus) else OrderStatus(str(status).upper()) if status is not None else None
        direction_value = direction if isinstance(direction, OrderDirection) else OrderDirection(str(direction).upper()) if direction is not None else None
        rows = self.all_orders()
        if symbol is not None:
            rows = [order for order in rows if order.symbol == str(symbol)]
        if status_value is not None:
            rows = [order for order in rows if order.status == status_value]
        if direction_value is not None:
            rows = [order for order in rows if order.direction == direction_value]
        return rows

    def history(self, date_range: tuple[str, str] | None = None) -> list[Order]:
        if date_range is None:
            return self.all_orders()
        start, end = date_range
        return [order for order in self.all_orders() if start <= order.created_at[:10] <= end]

    def cancel_active(self, reason: str) -> list[Order]:
        cancelled: list[Order] = []
        for order in list(self.active_orders()):
            order.mark_cancelled(reason)
            self.update(order)
            cancelled.append(order)
        return cancelled

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps([order.to_dict() for order in self.all_orders()], ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path | str, *, audit_logger: AuditLogger | None = None) -> "OrderBook":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        orders = [Order.from_dict(item) for item in payload] if isinstance(payload, list) else []
        return cls(orders, audit_logger=audit_logger)

    def _audit(self, event_type: str, order: Order) -> None:
        if self.audit_logger is None:
            return
        self.audit_logger.log_event(event_type, {"order": order.to_dict()})

    def _checkpoint(self) -> None:
        if self.checkpoint_manager is None:
            return
        self.checkpoint_manager.write_checkpoint("oms_order_book", {"orders": [order.to_dict() for order in self.all_orders()]})


def order_rows(orders: list[Order]) -> list[dict[str, Any]]:
    return [order.to_dict() for order in orders]
