from __future__ import annotations

from typing import Any


__all__ = [
    "AuditLogger",
    "configure_logging",
    "get_logger",
    "read_recent_audit_events",
    "read_recent_logs",
]


def __getattr__(name: str) -> Any:
    if name in {"configure_logging", "get_logger", "read_recent_logs"}:
        from src.logging import logger as logger_module

        return getattr(logger_module, name)
    if name in {"AuditLogger", "read_recent_audit_events"}:
        from src.logging import audit as audit_module

        return getattr(audit_module, name)
    raise AttributeError(f"module 'src.logging' has no attribute {name!r}")
