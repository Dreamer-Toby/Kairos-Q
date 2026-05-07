from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


@dataclass
class PerformanceReport:
    metrics: dict[str, Any]
    equity: pd.Series
    returns: pd.Series
    drawdown: pd.Series
    monthly_returns: pd.DataFrame
    quantstats_report_path: Path | None
    warnings: list[str]


def analyze_performance(
    equity_curve: pd.DataFrame | pd.Series,
    initial_cash: float,
    *,
    generate_quantstats: bool = False,
    report_path: Path | None = None,
) -> PerformanceReport:
    """Calculate core performance metrics and optionally render QuantStats HTML."""
    warnings: list[str] = []
    equity = _extract_equity_series(equity_curve)
    if equity.empty:
        raise ValueError("净值序列为空，无法计算绩效。")

    returns = equity.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    drawdown = equity / equity.cummax() - 1.0

    final_value = float(equity.iloc[-1])
    total_return = final_value / float(initial_cash) - 1.0 if initial_cash else np.nan
    periods = max(len(returns), 1)
    annual_return = (1.0 + total_return) ** (252.0 / periods) - 1.0 if total_return > -1 else -1.0
    annual_volatility = float(returns.std(ddof=0) * np.sqrt(252)) if not returns.empty else 0.0
    sharpe = _safe_div(float(returns.mean() * 252), annual_volatility)
    max_drawdown = float(drawdown.min()) if not drawdown.empty else 0.0
    calmar = _safe_div(annual_return, abs(max_drawdown))

    monthly_returns = _monthly_returns(returns)
    sortino = _sortino_ratio(returns)
    omega = _omega_ratio(returns)
    max_drawdown_duration_days = _max_drawdown_duration_days(equity, drawdown)
    monthly_win_rate = _monthly_win_rate(monthly_returns)
    longest_losing_months = _longest_losing_months(monthly_returns)
    quantstats_report_path: Path | None = None
    if generate_quantstats and report_path is not None:
        try:
            quantstats_report_path = _generate_quantstats_report(returns, report_path)
        except Exception as exc:  # noqa: BLE001 - QuantStats should not kill the backtest.
            warnings.append(f"QuantStats 报告生成失败: {exc}")

    return PerformanceReport(
        metrics={
            "initial_cash": float(initial_cash),
            "final_value": final_value,
            "total_return": float(total_return),
            "annual_return": float(annual_return),
            "annual_volatility": float(annual_volatility),
            "max_drawdown": max_drawdown,
            "sharpe": float(sharpe),
            "calmar": float(calmar),
            "sortino": sortino,
            "omega": omega,
            "max_drawdown_duration_days": int(max_drawdown_duration_days),
            "monthly_win_rate": monthly_win_rate,
            "longest_losing_months": int(longest_losing_months),
            "final_equity": final_value,
        },
        equity=equity,
        returns=returns,
        drawdown=drawdown,
        monthly_returns=monthly_returns,
        quantstats_report_path=quantstats_report_path,
        warnings=warnings,
    )


def _extract_equity_series(equity_curve: pd.DataFrame | pd.Series) -> pd.Series:
    if isinstance(equity_curve, pd.Series):
        equity = equity_curve.copy()
    else:
        if "value" not in equity_curve.columns:
            raise ValueError("equity_curve 必须包含 value 列。")
        if "date" in equity_curve.columns:
            equity = equity_curve.set_index(pd.to_datetime(equity_curve["date"]))["value"]
        else:
            equity = equity_curve["value"]

    equity = pd.to_numeric(equity, errors="coerce").dropna()
    equity.index = pd.DatetimeIndex(pd.to_datetime(equity.index))
    equity = equity.sort_index()
    return equity


def _monthly_returns(returns: pd.Series) -> pd.DataFrame:
    if returns.empty:
        return pd.DataFrame(columns=["year", "month", "return"])
    monthly = returns.resample("ME").apply(lambda values: (1.0 + values).prod() - 1.0)
    return pd.DataFrame(
        {
            "year": monthly.index.year,
            "month": monthly.index.month,
            "return": monthly.values,
        }
    )


def _sortino_ratio(returns: pd.Series) -> float | None:
    if returns.empty:
        return 0.0
    downside = returns[returns < 0]
    if downside.empty:
        return None
    downside_deviation = float(np.sqrt((downside**2).mean()) * np.sqrt(252))
    return _safe_div(float(returns.mean() * 252), downside_deviation)


def _omega_ratio(returns: pd.Series, threshold: float = 0.0) -> float | None:
    if returns.empty:
        return 0.0
    excess = returns - threshold
    gains = float(excess[excess > 0].sum())
    losses = float(abs(excess[excess < 0].sum()))
    if losses == 0:
        return None if gains > 0 else 0.0
    return gains / losses


def _max_drawdown_duration_days(equity: pd.Series, drawdown: pd.Series) -> int:
    if equity.empty or drawdown.empty or float(drawdown.min()) >= 0:
        return 0
    trough_date = drawdown.idxmin()
    equity_to_trough = equity.loc[:trough_date]
    if equity_to_trough.empty:
        return 0
    peak_value = float(equity_to_trough.cummax().iloc[-1])
    peak_dates = equity_to_trough[equity_to_trough >= peak_value].index
    peak_date = peak_dates[-1] if len(peak_dates) else equity_to_trough.index[0]
    recovery = equity.loc[trough_date:]
    recovery_dates = recovery[recovery >= peak_value].index
    end_date = recovery_dates[0] if len(recovery_dates) else equity.index[-1]
    return max(int((pd.Timestamp(end_date) - pd.Timestamp(peak_date)).days), 0)


def _monthly_win_rate(monthly_returns: pd.DataFrame) -> float:
    if monthly_returns.empty or "return" not in monthly_returns.columns:
        return 0.0
    values = pd.to_numeric(monthly_returns["return"], errors="coerce").dropna()
    if values.empty:
        return 0.0
    return float((values > 0).sum() / len(values))


def _longest_losing_months(monthly_returns: pd.DataFrame) -> int:
    if monthly_returns.empty or "return" not in monthly_returns.columns:
        return 0
    longest = 0
    current = 0
    for value in pd.to_numeric(monthly_returns["return"], errors="coerce").dropna():
        if value < 0:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return int(longest)


def _generate_quantstats_report(returns: pd.Series, report_path: Path) -> Path:
    import quantstats as qs

    report_path.parent.mkdir(parents=True, exist_ok=True)
    returns = returns.copy()
    returns.index = returns.index.tz_localize(None)
    qs.reports.html(returns, output=str(report_path), title="Quant Web Backtest Report")
    return report_path


def _safe_div(numerator: float, denominator: float) -> float:
    if denominator == 0 or np.isnan(denominator):
        return 0.0
    return numerator / denominator
