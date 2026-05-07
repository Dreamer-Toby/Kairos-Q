from __future__ import annotations

from src.oms import KillSwitch, RealTimeRiskController


class DummyNotifier:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, level: str, title: str, message: str, channel: str | None = None):
        self.sent.append((level, title, message))
        return {"level": level, "title": title, "message": message}


def _controller(tmp_path, **kwargs) -> tuple[RealTimeRiskController, DummyNotifier, KillSwitch]:
    notifier = DummyNotifier()
    kill_switch = KillSwitch(path=tmp_path / "kill_switch.json", notification_manager=notifier)
    controller = RealTimeRiskController(notification_manager=notifier, kill_switch=kill_switch, **kwargs)
    return controller, notifier, kill_switch


def test_daily_loss_limit_triggers_kill_switch(tmp_path) -> None:
    controller, notifier, kill_switch = _controller(tmp_path, daily_loss_limit=0.03)

    event = controller.check_daily_loss(start_value=100_000, current_value=96_000)

    assert event is not None
    assert event.level == "CRITICAL"
    assert event.triggered_kill_switch
    assert kill_switch.is_active()
    assert any(item[0] == "CRITICAL" for item in notifier.sent)


def test_single_trade_loss_sends_warning_without_kill(tmp_path) -> None:
    controller, _, kill_switch = _controller(tmp_path, max_trade_loss_pct=0.05)

    event = controller.check_trade_loss(entry_value=10_000, exit_value=9_000)

    assert event is not None
    assert event.level == "WARNING"
    assert not kill_switch.is_active()


def test_order_anomaly_detects_large_order(tmp_path) -> None:
    controller, _, _ = _controller(tmp_path, anomaly_sigma=2.0)

    event = controller.check_order_anomaly(order_value=1_000, historical_order_values=[100, 110, 90, 105])

    assert event is not None
    assert event.rule == "order_anomaly"


def test_drawdown_circuit_breaker_triggers_kill_switch(tmp_path) -> None:
    controller, _, kill_switch = _controller(tmp_path, drawdown_limit=0.10)

    event = controller.check_drawdown([100, 120, 105])

    assert event is not None
    assert event.rule == "drawdown_circuit_breaker"
    assert kill_switch.is_active()


def test_risk_status_reports_events_and_kill_switch(tmp_path) -> None:
    controller, _, _ = _controller(tmp_path, max_trade_loss_pct=0.05)
    controller.check_trade_loss(entry_value=10_000, exit_value=9_000)

    state = controller.status()

    assert len(state.events) == 1
    assert state.to_dict()["events"][0]["rule"] == "single_trade_loss"
