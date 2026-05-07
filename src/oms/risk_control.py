from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from src.logging import AuditLogger
from src.notifications import NotificationManager
from src.oms.kill_switch import KillSwitch


@dataclass
class RiskEvent:
    level: str
    rule: str
    message: str
    triggered_kill_switch: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "rule": self.rule,
            "message": self.message,
            "triggered_kill_switch": bool(self.triggered_kill_switch),
        }


@dataclass
class RiskControlState:
    events: list[RiskEvent] = field(default_factory=list)
    kill_switch_active: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "events": [event.to_dict() for event in self.events],
            "kill_switch_active": bool(self.kill_switch_active),
        }


class RealTimeRiskController:
    """Runtime risk checks for Paper Trading and future broker adapters."""

    def __init__(
        self,
        *,
        daily_loss_limit: float = 0.03,
        max_trade_loss_pct: float = 0.05,
        anomaly_sigma: float = 3.0,
        drawdown_limit: float = 0.10,
        notification_manager: NotificationManager | None = None,
        kill_switch: KillSwitch | None = None,
        audit_logger: AuditLogger | None = None,
    ) -> None:
        self.daily_loss_limit = float(daily_loss_limit)
        self.max_trade_loss_pct = float(max_trade_loss_pct)
        self.anomaly_sigma = float(anomaly_sigma)
        self.drawdown_limit = float(drawdown_limit)
        self.notification_manager = notification_manager or NotificationManager()
        self.kill_switch = kill_switch
        self.audit_logger = audit_logger
        self.events: list[RiskEvent] = []
        self.portfolio: Any | None = None
        self.current_prices: dict[str, float] = {}
        self.current_value: float | None = None
        self.intraday_start_value: float | None = None
        self.equity_values: list[float] = []
        self.last_market_update: str | None = None
        self._last_monitor_check: datetime | None = None
        self._monitor_interval = timedelta(seconds=30)

    def check_daily_loss(self, *, start_value: float, current_value: float) -> RiskEvent | None:
        if start_value <= 0:
            return None
        loss = current_value / start_value - 1.0
        if loss <= -self.daily_loss_limit:
            return self._trigger(
                level="CRITICAL",
                rule="daily_loss_limit",
                message=f"日内亏损 {loss:.2%} 超过限额 {self.daily_loss_limit:.2%}",
                activate_kill_switch=True,
            )
        return None

    def check_trade_loss(self, *, entry_value: float, exit_value: float) -> RiskEvent | None:
        if entry_value <= 0:
            return None
        loss = exit_value / entry_value - 1.0
        if loss <= -self.max_trade_loss_pct:
            return self._trigger(
                level="WARNING",
                rule="single_trade_loss",
                message=f"单笔亏损 {loss:.2%} 超过阈值 {self.max_trade_loss_pct:.2%}",
                activate_kill_switch=False,
            )
        return None

    def check_order_anomaly(self, *, order_value: float, historical_order_values: list[float] | pd.Series) -> RiskEvent | None:
        values = pd.Series(historical_order_values, dtype=float).dropna()
        if len(values) < 2:
            return None
        mean = float(values.mean())
        std = float(values.std(ddof=0))
        if std <= 0:
            return None
        threshold = mean + self.anomaly_sigma * std
        if float(order_value) > threshold:
            return self._trigger(
                level="WARNING",
                rule="order_anomaly",
                message=f"订单金额 {order_value:.2f} 超过历史均值 {self.anomaly_sigma:.1f} 个标准差阈值 {threshold:.2f}",
                activate_kill_switch=False,
            )
        return None

    def check_drawdown(self, equity_values: list[float] | pd.Series) -> RiskEvent | None:
        values = pd.Series(equity_values, dtype=float).dropna()
        if values.empty:
            return None
        peaks = values.cummax()
        drawdowns = values / peaks - 1.0
        max_drawdown = float(drawdowns.min())
        if max_drawdown <= -self.drawdown_limit:
            return self._trigger(
                level="CRITICAL",
                rule="drawdown_circuit_breaker",
                message=f"净值回撤 {max_drawdown:.2%} 超过熔断阈值 {self.drawdown_limit:.2%}",
                activate_kill_switch=True,
            )
        return None

    def status(self) -> RiskControlState:
        return RiskControlState(events=list(self.events), kill_switch_active=bool(self.kill_switch.is_active() if self.kill_switch else False))

    def realtime_status(self) -> dict[str, Any]:
        state = self.status().to_dict()
        state.update(
            {
                "current_value": self.current_value,
                "intraday_start_value": self.intraday_start_value,
                "current_drawdown": current_drawdown(self.equity_values),
                "last_market_update": self.last_market_update,
                "prices": dict(self.current_prices),
            }
        )
        return state

    def update_market_data(self, quotes: dict[str, Any], portfolio: Any | None = None) -> RiskControlState:
        if portfolio is not None:
            self.portfolio = portfolio
        if not quotes or self.portfolio is None:
            return self.status()
        for symbol, quote in quotes.items():
            price = getattr(quote, "last_price", None)
            if price is None and isinstance(quote, dict):
                price = quote.get("last_price")
            try:
                parsed = float(price)
            except Exception:
                continue
            if parsed > 0:
                self.current_prices[str(symbol)] = parsed
        if not self.current_prices:
            return self.status()
        try:
            value = float(self.portfolio.get_portfolio_value(self.current_prices))
        except Exception:
            return self.status()
        self.current_value = value
        self.last_market_update = datetime.now().isoformat(timespec="seconds")
        if self.intraday_start_value is None:
            self.intraday_start_value = value
        self.equity_values.append(value)
        self.check_daily_loss(start_value=float(self.intraday_start_value), current_value=value)
        self.check_drawdown(self.equity_values)
        return self.status()

    def start_monitoring(self, realtime_provider: Any, portfolio: Any, check_interval_seconds: int = 30) -> None:
        self.portfolio = portfolio
        self._monitor_interval = timedelta(seconds=max(int(check_interval_seconds), 1))

        def _handle_quote(_: Any) -> None:
            now = datetime.now()
            if self._last_monitor_check is not None and now - self._last_monitor_check < self._monitor_interval:
                return
            self._last_monitor_check = now
            self.update_market_data(realtime_provider.get_all_snapshots(), portfolio)

        realtime_provider.on_quote(_handle_quote)
        realtime_provider.start()

    def _trigger(self, *, level: str, rule: str, message: str, activate_kill_switch: bool) -> RiskEvent:
        triggered = False
        if activate_kill_switch and self.kill_switch is not None:
            self.kill_switch.activate(f"{rule}: {message}")
            triggered = True
        event = RiskEvent(level=level, rule=rule, message=message, triggered_kill_switch=triggered)
        self.events.append(event)
        self.notification_manager.send(level, f"实时风控触发: {rule}", message)
        if self.audit_logger is not None:
            self.audit_logger.log_event("real_time_risk_triggered", event.to_dict())
        return event


def current_drawdown(equity_values: list[float] | pd.Series) -> float:
    values = pd.Series(equity_values, dtype=float).dropna()
    if values.empty:
        return 0.0
    peak = np.maximum.accumulate(values.to_numpy())
    return float(values.iloc[-1] / peak[-1] - 1.0) if peak[-1] > 0 else 0.0
