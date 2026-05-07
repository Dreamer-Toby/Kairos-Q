from __future__ import annotations

from src.logging import AuditLogger
from src.oms.manager import OrderManager
from src.oms.order import Order, OrderDirection, OrderType


class ManualOverride:
    """Manual intervention helpers for OMS-controlled orders."""

    def __init__(self, order_manager: OrderManager, *, audit_logger: AuditLogger | None = None) -> None:
        self.order_manager = order_manager
        self.audit_logger = audit_logger
        self.frozen_symbols: set[str] = set()

    def manual_order(
        self,
        *,
        symbol: str,
        direction: OrderDirection | str,
        quantity: float,
        reason: str,
        price: float | None = None,
        order_type: OrderType | str = OrderType.MARKET,
    ) -> Order:
        order = Order(
            symbol=symbol,
            direction=direction,
            quantity=float(quantity),
            order_type=order_type,
            price=price,
            source="manual_override",
            metadata={"manual_reason": reason},
        )
        submitted = self.order_manager.submit_order(order)
        self._audit("manual_order", {"order": submitted.to_dict(), "reason": reason})
        return submitted

    def override_order(self, order_id: str, action: str, *, reason: str = "manual_override") -> Order:
        if str(action).lower() != "cancel":
            raise ValueError("Only cancel override is supported in the MVP")
        order = self.order_manager.cancel_order(order_id, reason=reason)
        self._audit("manual_order_override", {"order_id": order_id, "action": action, "reason": reason})
        return order

    def freeze_symbol(self, symbol: str, reason: str) -> None:
        text = str(symbol)
        self.frozen_symbols.add(text)
        config = getattr(getattr(self.order_manager, "pretrade_checker", None), "config", None)
        if config is not None and text not in config.frozen_symbols:
            config.frozen_symbols.append(text)
        self._audit("manual_symbol_frozen", {"symbol": symbol, "reason": reason})

    def unfreeze_symbol(self, symbol: str) -> None:
        text = str(symbol)
        self.frozen_symbols.discard(text)
        config = getattr(getattr(self.order_manager, "pretrade_checker", None), "config", None)
        if config is not None:
            config.frozen_symbols = [item for item in config.frozen_symbols if item != text]
        self._audit("manual_symbol_unfrozen", {"symbol": symbol})

    def is_frozen(self, symbol: str) -> bool:
        return str(symbol) in self.frozen_symbols

    def _audit(self, event_type: str, payload: dict) -> None:
        if self.audit_logger is not None:
            self.audit_logger.log_event(event_type, payload)
