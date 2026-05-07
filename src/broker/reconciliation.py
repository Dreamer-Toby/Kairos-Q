from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Mapping

from src.broker.base import AccountBalance, Position
from src.logging import AuditLogger
from src.notifications import NotificationManager


@dataclass
class PositionDifference:
    symbol: str
    internal_quantity: float
    broker_quantity: float
    difference: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "internal_quantity": float(self.internal_quantity),
            "broker_quantity": float(self.broker_quantity),
            "difference": float(self.difference),
            "reason": self.reason,
        }


@dataclass
class ReconciliationResult:
    date: str
    status: str
    matched_symbols: list[str]
    differences: list[PositionDifference] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "status": self.status,
            "matched_symbols": list(self.matched_symbols),
            "differences": [item.to_dict() for item in self.differences],
        }


@dataclass
class BalanceReconciliation:
    date: str
    status: str
    internal_cash: float
    broker_cash: float
    difference: float
    tolerance: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "status": self.status,
            "internal_cash": float(self.internal_cash),
            "broker_cash": float(self.broker_cash),
            "difference": float(self.difference),
            "tolerance": float(self.tolerance),
        }


class ReconciliationEngine:
    def __init__(
        self,
        *,
        quantity_tolerance: float = 1e-9,
        cash_tolerance: float = 0.01,
        notification_manager: NotificationManager | None = None,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.quantity_tolerance = float(quantity_tolerance)
        self.cash_tolerance = float(cash_tolerance)
        self.notification_manager = notification_manager or NotificationManager()
        self.audit_logger = audit_logger

    def reconcile_positions(
        self,
        internal_positions: Mapping[str, float],
        broker_positions: Mapping[str, Position | float],
        *,
        report_date: Any | None = None,
    ) -> ReconciliationResult:
        target_date = _date_text(report_date)
        broker_qty = {
            str(symbol): float(value.quantity if isinstance(value, Position) else value)
            for symbol, value in broker_positions.items()
        }
        internal_qty = {str(symbol): float(quantity) for symbol, quantity in internal_positions.items()}
        matched: list[str] = []
        differences: list[PositionDifference] = []
        for symbol in sorted(set(internal_qty) | set(broker_qty)):
            internal = internal_qty.get(symbol, 0.0)
            broker = broker_qty.get(symbol, 0.0)
            diff = internal - broker
            if abs(diff) <= self.quantity_tolerance:
                matched.append(symbol)
                continue
            reason = "quantity_mismatch"
            if symbol not in internal_qty:
                reason = "broker_only"
            elif symbol not in broker_qty:
                reason = "internal_only"
            differences.append(PositionDifference(symbol=symbol, internal_quantity=internal, broker_quantity=broker, difference=diff, reason=reason))
        result = ReconciliationResult(date=target_date, status="ok" if not differences else "mismatch", matched_symbols=matched, differences=differences)
        self._record_position_result(result)
        return result

    def reconcile_balance(self, internal_cash: float, broker_balance: AccountBalance, *, report_date: Any | None = None) -> BalanceReconciliation:
        difference = float(internal_cash) - float(broker_balance.cash)
        result = BalanceReconciliation(
            date=_date_text(report_date),
            status="ok" if abs(difference) <= self.cash_tolerance else "mismatch",
            internal_cash=float(internal_cash),
            broker_cash=float(broker_balance.cash),
            difference=difference,
            tolerance=self.cash_tolerance,
        )
        self._record_balance_result(result)
        return result

    def build_report(self, positions: ReconciliationResult, balance: BalanceReconciliation) -> dict[str, Any]:
        status = "ok" if positions.status == "ok" and balance.status == "ok" else "mismatch"
        return {"status": status, "positions": positions.to_dict(), "balance": balance.to_dict()}

    def _record_position_result(self, result: ReconciliationResult) -> None:
        if self.audit_logger is not None:
            self.audit_logger.log_event("broker_position_reconciliation", result.to_dict())
        if result.differences:
            self.notification_manager.send("WARNING", "持仓对账差异", f"{len(result.differences)} 个标的存在差异")

    def _record_balance_result(self, result: BalanceReconciliation) -> None:
        if self.audit_logger is not None:
            self.audit_logger.log_event("broker_balance_reconciliation", result.to_dict())
        if result.status != "ok":
            self.notification_manager.send("WARNING", "资金对账差异", f"现金差异 {result.difference:.2f}")


def _date_text(value: Any | None) -> str:
    return date.today().isoformat() if value is None else str(value)[:10]
