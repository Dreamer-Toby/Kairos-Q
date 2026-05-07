from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from src.notifications import NotificationManager


@dataclass(frozen=True)
class DecayAlert:
    level: str
    metric: str
    message: str


@dataclass(frozen=True)
class DecayReport:
    metrics: dict[str, Any]
    alerts: list[DecayAlert] = field(default_factory=list)
    rolling_metrics: pd.DataFrame = field(default_factory=pd.DataFrame)

    def to_dict(self) -> dict[str, Any]:
        return {
            "metrics": dict(self.metrics),
            "alerts": [alert.__dict__ for alert in self.alerts],
        }


class DecayMonitor:
    def __init__(
        self,
        *,
        window: int = 60,
        sharpe_threshold: float = 0.5,
        deviation_threshold: float = 0.20,
        notification_manager: NotificationManager | None = None,
    ) -> None:
        self.window = int(window)
        self.sharpe_threshold = float(sharpe_threshold)
        self.deviation_threshold = float(deviation_threshold)
        self.notification_manager = notification_manager or NotificationManager()

    def rolling_sharpe(self, equity: pd.Series | pd.DataFrame) -> pd.Series:
        returns = _equity_series(equity).pct_change().replace([np.inf, -np.inf], np.nan)
        rolling_mean = returns.rolling(self.window).mean()
        rolling_std = returns.rolling(self.window).std(ddof=0)
        return (rolling_mean / rolling_std * np.sqrt(252)).replace([np.inf, -np.inf], np.nan)

    def rolling_alpha(self, strategy_equity: pd.Series | pd.DataFrame, benchmark_equity: pd.Series | pd.DataFrame) -> pd.Series:
        strategy_returns = _equity_series(strategy_equity).pct_change()
        benchmark_returns = _equity_series(benchmark_equity).pct_change()
        aligned = pd.concat([strategy_returns, benchmark_returns], axis=1, join="inner").dropna()
        if aligned.empty:
            return pd.Series(dtype=float)
        excess = aligned.iloc[:, 0] - aligned.iloc[:, 1]
        return excess.rolling(self.window).apply(lambda values: (1.0 + values).prod() - 1.0, raw=False)

    def backtest_deviation(self, paper_equity: pd.Series | pd.DataFrame, expected_equity: pd.Series | pd.DataFrame) -> pd.Series:
        paper = _normalize(_equity_series(paper_equity))
        expected = _normalize(_equity_series(expected_equity))
        aligned = pd.concat([paper, expected], axis=1, join="inner").dropna()
        if aligned.empty:
            return pd.Series(dtype=float)
        return aligned.iloc[:, 0] / aligned.iloc[:, 1] - 1.0

    def evaluate(
        self,
        paper_equity: pd.Series | pd.DataFrame,
        *,
        benchmark_equity: pd.Series | pd.DataFrame | None = None,
        expected_equity: pd.Series | pd.DataFrame | None = None,
        backtest_max_drawdown: float | None = None,
        send_notifications: bool = False,
    ) -> DecayReport:
        equity = _equity_series(paper_equity)
        rolling_sharpe = self.rolling_sharpe(equity)
        rolling_alpha = self.rolling_alpha(equity, benchmark_equity) if benchmark_equity is not None else pd.Series(dtype=float)
        deviation = self.backtest_deviation(equity, expected_equity) if expected_equity is not None else pd.Series(dtype=float)
        drawdown = equity / equity.cummax() - 1.0
        current_max_drawdown = float(drawdown.min()) if not drawdown.empty else 0.0

        latest_sharpe = _last_valid(rolling_sharpe)
        latest_alpha = _last_valid(rolling_alpha)
        latest_deviation = _last_valid(deviation)
        alerts: list[DecayAlert] = []
        if latest_sharpe is not None and latest_sharpe < self.sharpe_threshold:
            alerts.append(DecayAlert("WARNING", "rolling_sharpe", f"滚动 Sharpe {latest_sharpe:.3f} 低于阈值 {self.sharpe_threshold:.3f}"))
        if latest_deviation is not None and abs(latest_deviation) > self.deviation_threshold:
            alerts.append(DecayAlert("WARNING", "backtest_deviation", f"Paper 与回测偏离 {latest_deviation:.2%} 超过阈值 {self.deviation_threshold:.2%}"))
        if backtest_max_drawdown is not None and abs(current_max_drawdown) > abs(float(backtest_max_drawdown)):
            alerts.append(DecayAlert("CRITICAL", "max_drawdown_extension", f"Paper 最大回撤 {current_max_drawdown:.2%} 超过回测最大回撤 {float(backtest_max_drawdown):.2%}"))

        if send_notifications:
            for alert in alerts:
                self.notification_manager.send(alert.level, f"策略衰减告警: {alert.metric}", alert.message)

        rolling = pd.DataFrame({"rolling_sharpe": rolling_sharpe})
        if not rolling_alpha.empty:
            rolling["rolling_alpha"] = rolling_alpha
        if not deviation.empty:
            rolling["backtest_deviation"] = deviation
        return DecayReport(
            metrics={
                "latest_rolling_sharpe": latest_sharpe,
                "latest_rolling_alpha": latest_alpha,
                "latest_backtest_deviation": latest_deviation,
                "current_max_drawdown": current_max_drawdown,
                "alert_count": len(alerts),
            },
            alerts=alerts,
            rolling_metrics=rolling,
        )


def _equity_series(equity: pd.Series | pd.DataFrame) -> pd.Series:
    if isinstance(equity, pd.DataFrame):
        if "value" in equity.columns:
            series = equity.set_index(pd.to_datetime(equity["date"]))["value"] if "date" in equity.columns else equity["value"]
        else:
            series = equity.iloc[:, 0]
    else:
        series = equity
    series = pd.to_numeric(series, errors="coerce").dropna()
    series.index = pd.DatetimeIndex(pd.to_datetime(series.index))
    return series.sort_index()


def _normalize(series: pd.Series) -> pd.Series:
    if series.empty or float(series.iloc[0]) == 0:
        return series
    return series / float(series.iloc[0])


def _last_valid(series: pd.Series) -> float | None:
    values = pd.to_numeric(series, errors="coerce").dropna()
    if values.empty:
        return None
    return float(values.iloc[-1])
