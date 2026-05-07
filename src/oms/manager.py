from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from src.broker.base import BrokerAdapter, BrokerOrderStatus
from src.logging import AuditLogger
from src.oms.kill_switch import KillSwitch
from src.oms.order import ACTIVE_STATUSES, Order, OrderStatus
from src.oms.order_book import OrderBook
from src.oms.pretrade import PreTradeChecker, PreTradeContext


class OrderManager:
    """Single entrypoint for OMS order state transitions."""

    def __init__(
        self,
        *,
        order_book: OrderBook | None = None,
        pretrade_checker: PreTradeChecker | None = None,
        default_context: PreTradeContext | None = None,
        kill_switch: KillSwitch | None = None,
        audit_logger: AuditLogger | None = None,
        broker_adapter: BrokerAdapter | None = None,
        checkpoint_manager: Any | None = None,
        auto_fill: bool = True,
        retry_on_reject: bool = False,
        max_retries: int = 0,
        timeout_seconds: int = 60,
    ) -> None:
        self.audit_logger = audit_logger
        self.order_book = order_book or OrderBook(audit_logger=audit_logger, checkpoint_manager=checkpoint_manager)
        self.pretrade_checker = pretrade_checker or PreTradeChecker()
        self.default_context = default_context
        self.kill_switch = kill_switch or KillSwitch()
        self.broker_adapter = broker_adapter
        self.auto_fill = bool(auto_fill)
        self.retry_on_reject = bool(retry_on_reject)
        self.max_retries = int(max_retries)
        self.timeout_seconds = int(timeout_seconds)

    def submit_order(self, order: Order, *, context: PreTradeContext | None = None) -> Order:
        if order.order_id not in {item.order_id for item in self.order_book.all_orders()}:
            self.order_book.add(order)
        if self.kill_switch.is_active():
            order.mark_rejected("kill_switch_active")
            self.order_book.update(order)
            return order

        self._ensure_status(order, OrderStatus.CREATED)
        order.mark_pending_risk()
        self.order_book.update(order)
        result = self.pretrade_checker.check(order, context or self.default_context)
        if not result.passed:
            order.transition(OrderStatus.REJECTED, reject_reason="; ".join(result.failed_rules + result.details))
            self.order_book.update(order)
            if self.retry_on_reject and order.retry_count < self.max_retries:
                return self.retry_order(order.order_id, context=context)
            return order

        order.mark_approved()
        self.order_book.update(order)
        order.mark_submitted()
        self.order_book.update(order)
        if self.broker_adapter is not None:
            ack = self.broker_adapter.submit_order(order)
            order.metadata["broker_order_id"] = ack.broker_order_id
            order.metadata["broker_status"] = ack.status.value
            order.metadata["broker_message"] = ack.message
            self._apply_broker_status(order, ack.status)
            self.order_book.update(order)
        elif self.auto_fill:
            order.mark_filled(filled_price=order.price or 0.0)
            self.order_book.update(order)
        return order

    def cancel_order(self, order_id: str, reason: str = "manual_cancel") -> Order:
        order = self.get_order(order_id)
        broker_order_id = order.metadata.get("broker_order_id")
        if self.broker_adapter is not None and broker_order_id:
            self.broker_adapter.cancel_order(str(broker_order_id))
        order.mark_cancelled(reason)
        self.order_book.update(order)
        return order

    def cancel_all_active(self, reason: str = "cancel_all") -> list[Order]:
        return self.order_book.cancel_active(reason)

    def get_order(self, order_id: str) -> Order:
        return self.order_book.get(order_id)

    def get_active_orders(self) -> list[Order]:
        return self.order_book.active_orders()

    def get_order_history(self, date_range: tuple[str, str] | None = None) -> list[Order]:
        return self.order_book.history(date_range)

    def handle_timeouts(self, *, now: datetime | None = None) -> list[Order]:
        current = now or datetime.now()
        cancelled: list[Order] = []
        for order in list(self.order_book.all_orders()):
            if order.status not in {OrderStatus.SUBMITTED, OrderStatus.PARTIAL_FILL}:
                continue
            reference = _parse_time(order.submitted_at or order.created_at)
            if current - reference >= timedelta(seconds=self.timeout_seconds):
                broker_order_id = order.metadata.get("broker_order_id")
                if self.broker_adapter is not None and broker_order_id:
                    self.broker_adapter.cancel_order(str(broker_order_id))
                order.mark_cancelled("order_timeout")
                self.order_book.update(order)
                cancelled.append(order)
        return cancelled

    def sync_order_status(self, order_id: str) -> Order:
        if self.broker_adapter is None:
            return self.get_order(order_id)
        order = self.get_order(order_id)
        broker_order_id = order.metadata.get("broker_order_id")
        if not broker_order_id:
            return order
        broker_status = self.broker_adapter.query_order(str(broker_order_id))
        order.metadata["broker_status"] = broker_status.value
        self._apply_broker_status(order, broker_status)
        self.order_book.update(order)
        return order

    def sync_all_active(self) -> list[Order]:
        return [self.sync_order_status(order.order_id) for order in self.get_active_orders()]

    def retry_order(self, order_id: str, *, context: PreTradeContext | None = None) -> Order:
        order = self.get_order(order_id)
        order.reset_for_retry()
        self.order_book.update(order)
        return self.submit_order(order, context=context)

    def _ensure_status(self, order: Order, status: OrderStatus) -> None:
        if order.status != status:
            raise ValueError(f"Order {order.order_id} must be {status.value}, got {order.status.value}")

    def _apply_broker_status(self, order: Order, broker_status: BrokerOrderStatus) -> None:
        filled_quantity = float(order.metadata.get("broker_filled_quantity", 0.0) or 0.0)
        filled_price = float(order.metadata.get("broker_filled_price", order.price or 0.0) or 0.0)
        if self.broker_adapter is not None:
            broker_order_id = order.metadata.get("broker_order_id")
            payload = getattr(self.broker_adapter, "orders", {}).get(broker_order_id) if broker_order_id else None
            if payload:
                filled_quantity = float(payload.get("filled_quantity", filled_quantity) or 0.0)
                filled_price = float(payload.get("filled_price", filled_price) or 0.0)
                order.metadata["broker_filled_quantity"] = filled_quantity
                order.metadata["broker_filled_price"] = filled_price
        if broker_status in {BrokerOrderStatus.FILLED, BrokerOrderStatus.PARTIAL_FILL}:
            if broker_status == BrokerOrderStatus.FILLED and order.status != OrderStatus.FILLED:
                order.mark_filled(filled_quantity=filled_quantity or order.quantity, filled_price=filled_price or order.price or 0.0)
            elif broker_status == BrokerOrderStatus.PARTIAL_FILL and order.status == OrderStatus.SUBMITTED:
                order.mark_partial_fill(filled_quantity=filled_quantity, filled_price=filled_price or order.price or 0.0)
        elif broker_status == BrokerOrderStatus.CANCELLED and order.status in ACTIVE_STATUSES:
            order.mark_cancelled("broker_cancelled")
        elif broker_status == BrokerOrderStatus.REJECTED and order.status in ACTIVE_STATUSES:
            order.transition(OrderStatus.REJECTED, reject_reason="broker_rejected")


def _parse_time(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return datetime.now()
