from __future__ import annotations

import json

from src.logging import AuditLogger
from src.oms import KillSwitch, ManualOverride, Order, OrderManager, OrderStatus, PreTradeChecker, PreTradeConfig


class DummyNotifier:
    def send(self, level: str, title: str, message: str, channel: str | None = None):
        return {"level": level, "title": title, "message": message}


def _manager(tmp_path, audit_logger=None) -> OrderManager:
    return OrderManager(
        kill_switch=KillSwitch(path=tmp_path / "kill.json", notification_manager=DummyNotifier()),
        pretrade_checker=PreTradeChecker(PreTradeConfig(enable_concentration=False, enable_liquidity=False, enable_max_order_value=False)),
        audit_logger=audit_logger,
    )


def test_manual_order_is_marked_as_manual_override(tmp_path) -> None:
    override = ManualOverride(_manager(tmp_path))

    order = override.manual_order(symbol="510300", direction="BUY", quantity=100, price=4.0, reason="test")

    assert order.status == OrderStatus.FILLED
    assert order.source == "manual_override"
    assert order.metadata["manual_reason"] == "test"


def test_freeze_symbol_blocks_new_orders(tmp_path) -> None:
    manager = _manager(tmp_path)
    override = ManualOverride(manager)

    override.freeze_symbol("510300", "halt")
    order = manager.submit_order(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))

    assert order.status == OrderStatus.REJECTED
    assert "frozen_symbol" in (order.reject_reason or "")


def test_manual_override_writes_audit_log(tmp_path) -> None:
    audit = AuditLogger(tmp_path / "audit")
    override = ManualOverride(_manager(tmp_path, audit_logger=audit), audit_logger=audit)

    override.manual_order(symbol="510300", direction="BUY", quantity=100, price=4.0, reason="audit")

    lines = list((tmp_path / "audit").glob("audit_*.jsonl"))[0].read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert any(record["event_type"] == "manual_order" for record in records)
