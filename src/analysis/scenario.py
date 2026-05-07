from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ScenarioResult:
    labels: pd.Series
    scenario_metrics: pd.DataFrame
    best_scenario: str | None
    worst_scenario: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "best_scenario": self.best_scenario,
            "worst_scenario": self.worst_scenario,
            "scenario_metrics": self.scenario_metrics.to_dict(orient="records"),
        }


class ScenarioAnalyzer:
    def __init__(self, *, window: int = 20, trend_threshold: float = 0.05, high_vol_threshold: float = 0.25) -> None:
        self.window = int(window)
        self.trend_threshold = float(trend_threshold)
        self.high_vol_threshold = float(high_vol_threshold)

    def classify_market(self, benchmark_returns: pd.Series) -> pd.Series:
        returns = _return_series(benchmark_returns)
        rolling_return = returns.rolling(self.window).apply(lambda values: (1.0 + values).prod() - 1.0, raw=False)
        rolling_vol = returns.rolling(self.window).std(ddof=0) * np.sqrt(252)
        labels = pd.Series("range", index=returns.index, dtype=object)
        labels[rolling_return > self.trend_threshold] = "bull"
        labels[rolling_return < -self.trend_threshold] = "bear"
        labels[rolling_vol > self.high_vol_threshold] = "high_volatility"
        return labels

    def analyze(self, strategy_returns: pd.Series, benchmark_returns: pd.Series) -> ScenarioResult:
        strategy = _return_series(strategy_returns)
        benchmark = _return_series(benchmark_returns)
        labels = self.classify_market(benchmark)
        aligned = pd.concat([strategy.rename("strategy_return"), labels.rename("scenario")], axis=1, join="inner").dropna()
        if aligned.empty:
            return ScenarioResult(labels=labels, scenario_metrics=pd.DataFrame(), best_scenario=None, worst_scenario=None)

        rows: list[dict[str, Any]] = []
        total_periods = len(aligned)
        for scenario, group in aligned.groupby("scenario"):
            returns = pd.to_numeric(group["strategy_return"], errors="coerce").dropna()
            if returns.empty:
                continue
            equity = (1.0 + returns).cumprod()
            drawdown = equity / equity.cummax() - 1.0
            annual_vol = float(returns.std(ddof=0) * np.sqrt(252))
            sharpe = float((returns.mean() * 252) / annual_vol) if annual_vol else 0.0
            rows.append(
                {
                    "scenario": scenario,
                    "periods": int(len(returns)),
                    "time_share": float(len(returns) / total_periods),
                    "total_return": float(equity.iloc[-1] - 1.0),
                    "sharpe": sharpe,
                    "max_drawdown": float(drawdown.min()) if not drawdown.empty else 0.0,
                }
            )
        metrics = pd.DataFrame(rows)
        if metrics.empty:
            return ScenarioResult(labels=labels, scenario_metrics=metrics, best_scenario=None, worst_scenario=None)
        best = str(metrics.sort_values("total_return", ascending=False).iloc[0]["scenario"])
        worst = str(metrics.sort_values("total_return", ascending=True).iloc[0]["scenario"])
        return ScenarioResult(labels=labels, scenario_metrics=metrics, best_scenario=best, worst_scenario=worst)


def _return_series(values: pd.Series | pd.DataFrame) -> pd.Series:
    if isinstance(values, pd.DataFrame):
        if "return" in values.columns:
            series = values.set_index(pd.to_datetime(values["date"]))["return"] if "date" in values.columns else values["return"]
        elif "value" in values.columns:
            equity = values.set_index(pd.to_datetime(values["date"]))["value"] if "date" in values.columns else values["value"]
            series = equity.pct_change()
        else:
            series = values.iloc[:, 0]
    else:
        series = values
    series = pd.to_numeric(series, errors="coerce").dropna()
    series.index = pd.DatetimeIndex(pd.to_datetime(series.index))
    return series.sort_index()
