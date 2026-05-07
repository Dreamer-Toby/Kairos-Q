from __future__ import annotations

import pandas as pd
import pytest

from src.analysis.decay_monitor import DecayMonitor


class DummyNotificationManager:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    def send(self, level: str, title: str, message: str, channel=None):
        self.sent.append((level, title, message))


def _equity(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2024-01-01", periods=len(values), freq="D"))


def test_rolling_sharpe_returns_series() -> None:
    monitor = DecayMonitor(window=3)
    equity = _equity([100, 101, 99, 102, 101, 103])

    rolling = monitor.rolling_sharpe(equity)

    assert len(rolling) == len(equity)
    assert rolling.dropna().empty is False


def test_rolling_alpha_uses_benchmark_returns() -> None:
    monitor = DecayMonitor(window=2)
    strategy = _equity([100, 102, 104, 106])
    benchmark = _equity([100, 101, 102, 103])

    alpha = monitor.rolling_alpha(strategy, benchmark)

    assert alpha.dropna().iloc[-1] > 0


def test_backtest_deviation_normalizes_curves() -> None:
    monitor = DecayMonitor(window=2)
    paper = _equity([1_000, 900])
    expected = _equity([10_000, 10_000])

    deviation = monitor.backtest_deviation(paper, expected)

    assert deviation.iloc[-1] == pytest.approx(-0.1)


def test_decay_monitor_triggers_sharpe_and_deviation_alerts() -> None:
    monitor = DecayMonitor(window=3, sharpe_threshold=0.5, deviation_threshold=0.05)
    paper = _equity([100, 99, 98, 97, 96, 95])
    expected = _equity([100, 100, 100, 100, 100, 100])

    report = monitor.evaluate(paper, expected_equity=expected)

    metrics = {alert.metric for alert in report.alerts}
    assert "rolling_sharpe" in metrics
    assert "backtest_deviation" in metrics
    assert report.metrics["alert_count"] >= 2


def test_decay_monitor_triggers_drawdown_critical_alert() -> None:
    monitor = DecayMonitor(window=2)
    paper = _equity([100, 90, 80])

    report = monitor.evaluate(paper, backtest_max_drawdown=-0.1)

    assert any(alert.level == "CRITICAL" and alert.metric == "max_drawdown_extension" for alert in report.alerts)


def test_decay_monitor_sends_notifications_when_requested() -> None:
    notifier = DummyNotificationManager()
    monitor = DecayMonitor(window=2, notification_manager=notifier)
    paper = _equity([100, 90, 80])

    monitor.evaluate(paper, backtest_max_drawdown=-0.05, send_notifications=True)

    assert notifier.sent
    assert notifier.sent[0][0] == "WARNING" or notifier.sent[0][0] == "CRITICAL"
