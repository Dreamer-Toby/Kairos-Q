from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
from typing import Any

from src.config import DATA_DIR
from src.logging import AuditLogger
from src.notifications import NotificationManager
from src.oms.order import Order, OrderStatus
from src.oms.order_book import OrderBook
from src.recovery.checkpoint import CheckpointManager


@dataclass
class RecoveryResult:
    abnormal_shutdown: bool
    recovered_modules: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    order_book: OrderBook | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "abnormal_shutdown": bool(self.abnormal_shutdown),
            "recovered_modules": list(self.recovered_modules),
            "warnings": list(self.warnings),
            "order_count": len(self.order_book.all_orders()) if self.order_book is not None else 0,
        }


class RecoveryManager:
    """Recover local runtime state after abnormal shutdown without re-submitting orders."""

    def __init__(
        self,
        *,
        checkpoint_manager: CheckpointManager | None = None,
        lock_path: Path | str = DATA_DIR / "runtime.lock",
        notification_manager: NotificationManager | None = None,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.checkpoint_manager = checkpoint_manager or CheckpointManager()
        self.lock_path = Path(lock_path)
        self.notification_manager = notification_manager or NotificationManager()
        self.audit_logger = audit_logger

    def mark_startup(self) -> None:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        self.lock_path.write_text(json.dumps({"started_at": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")

    def mark_clean_shutdown(self) -> None:
        self.lock_path.unlink(missing_ok=True)

    def was_abnormal_shutdown(self) -> bool:
        return self.lock_path.exists()

    def recover(self) -> RecoveryResult:
        abnormal = self.was_abnormal_shutdown()
        result = RecoveryResult(abnormal_shutdown=abnormal)
        if not abnormal:
            self._audit("recovery_check", result.to_dict())
            return result

        order_checkpoint = self.checkpoint_manager.latest("oms_order_book")
        if order_checkpoint is not None:
            orders = [Order.from_dict(item) for item in order_checkpoint.state_data.get("orders", [])]
            for order in orders:
                if order.status == OrderStatus.SUBMITTED:
                    order.status = OrderStatus.UNKNOWN
                    order.metadata["recovery_note"] = "submitted_before_crash_manual_confirmation_required"
            result.order_book = OrderBook(orders)
            result.recovered_modules.append("oms_order_book")
            result.warnings.append("submitted_orders_marked_unknown")

        paper_checkpoint = self.checkpoint_manager.latest("paper_trading")
        if paper_checkpoint is not None:
            result.recovered_modules.append("paper_trading")

        self.notification_manager.send("WARNING", "系统异常关闭恢复", "已从 checkpoint 恢复状态，未自动重复下单")
        self._audit("recovery_completed", result.to_dict())
        return result

    def _audit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.audit_logger is not None:
            self.audit_logger.log_event(event_type, payload)
