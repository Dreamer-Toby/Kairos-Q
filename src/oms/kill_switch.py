from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Mapping

from src.config import OMS_DIR
from src.logging import AuditLogger
from src.notifications import NotificationManager


@dataclass
class KillSwitchState:
    active: bool = False
    reason: str | None = None
    activated_at: str | None = None
    deactivated_at: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "active": bool(self.active),
            "reason": self.reason,
            "activated_at": self.activated_at,
            "deactivated_at": self.deactivated_at,
            "history": list(self.history),
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "KillSwitchState":
        return cls(
            active=bool(payload.get("active", False)),
            reason=payload.get("reason"),
            activated_at=payload.get("activated_at"),
            deactivated_at=payload.get("deactivated_at"),
            history=list(payload.get("history") or []),
        )


class KillSwitch:
    """Persistent emergency stop for OMS order intake."""

    def __init__(
        self,
        path: Path | str = OMS_DIR / "kill_switch.json",
        *,
        notification_manager: NotificationManager | None = None,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.path = Path(path)
        self.notification_manager = notification_manager or NotificationManager()
        self.audit_logger = audit_logger
        self.state = self._load()

    def activate(self, reason: str, *, order_manager: Any | None = None) -> KillSwitchState:
        now = _now_text()
        self.state.active = True
        self.state.reason = str(reason)
        self.state.activated_at = now
        self.state.history.append({"action": "activate", "reason": str(reason), "timestamp": now})
        if order_manager is not None:
            order_manager.cancel_all_active("kill_switch_active")
        self._save()
        self.notification_manager.send("CRITICAL", "Kill Switch 已激活", str(reason))
        self._audit("kill_switch_activated", {"reason": str(reason)})
        return self.state

    def deactivate(self, *, reason: str = "manual_confirmed") -> KillSwitchState:
        now = _now_text()
        self.state.active = False
        self.state.deactivated_at = now
        self.state.history.append({"action": "deactivate", "reason": str(reason), "timestamp": now})
        self._save()
        self.notification_manager.send("WARNING", "Kill Switch 已解除", str(reason))
        self._audit("kill_switch_deactivated", {"reason": str(reason)})
        return self.state

    def is_active(self) -> bool:
        self.state = self._load()
        return bool(self.state.active)

    def to_dict(self) -> dict[str, Any]:
        self.state = self._load()
        return self.state.to_dict()

    def _load(self) -> KillSwitchState:
        if not self.path.exists():
            return KillSwitchState()
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return KillSwitchState(active=True, reason="kill_switch_state_unreadable", activated_at=_now_text())
        return KillSwitchState.from_dict(payload if isinstance(payload, Mapping) else {})

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.state.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")

    def _audit(self, event_type: str, payload: Mapping[str, Any]) -> None:
        if self.audit_logger is not None:
            self.audit_logger.log_event(event_type, payload)


def _now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")
