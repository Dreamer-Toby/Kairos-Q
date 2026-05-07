from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd


@dataclass
class MonteCarloResult:
    simulation_count: int
    confidence_level: float
    realized_total_return: float
    realized_max_drawdown: float
    realized_sharpe: float
    realized_return_percentile: float
    summary: dict[str, Any]
    return_distribution: pd.DataFrame
    drawdown_distribution: pd.DataFrame
    sharpe_distribution: pd.DataFrame
    histogram_data: dict[str, pd.DataFrame]
    confidence_band: pd.DataFrame
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "simulation_count": self.simulation_count,
            "confidence_level": self.confidence_level,
            "realized_total_return": self.realized_total_return,
            "realized_max_drawdown": self.realized_max_drawdown,
            "realized_sharpe": self.realized_sharpe,
            "realized_return_percentile": self.realized_return_percentile,
            "summary": self.summary,
            "return_distribution": self.return_distribution.to_dict(orient="records"),
            "drawdown_distribution": self.drawdown_distribution.to_dict(orient="records"),
            "sharpe_distribution": self.sharpe_distribution.to_dict(orient="records"),
            "histogram_data": {name: frame.to_dict(orient="records") for name, frame in self.histogram_data.items()},
            "confidence_band": self.confidence_band.to_dict(orient="records"),
            "warnings": self.warnings,
        }


class MonteCarloSimulator:
    """Bootstrap Monte Carlo simulator for daily return paths."""

    def __init__(self, simulations: int = 1000, confidence_level: float = 0.95, seed: int | None = None) -> None:
        self.simulations = int(simulations)
        self.confidence_level = float(confidence_level)
        self.seed = seed

    def simulate(
        self,
        returns_or_equity: pd.Series | pd.DataFrame,
        *,
        initial_value: float | None = None,
    ) -> MonteCarloResult:
        returns = _extract_returns(returns_or_equity)
        if returns.empty:
            raise ValueError("收益序列为空，无法执行 Monte Carlo 模拟。")
        if not 0 < self.confidence_level < 1:
            raise ValueError("confidence_level 必须在 0 和 1 之间。")

        initial_value = float(initial_value or 1.0)
        rng = np.random.default_rng(self.seed)
        sample_count = max(int(self.simulations), 1)
        path_length = len(returns)
        total_returns: list[float] = []
        drawdowns: list[float] = []
        sharpes: list[float] = []
        paths: list[np.ndarray] = []

        for _ in range(sample_count):
            sampled = rng.choice(returns.to_numpy(dtype=float), size=path_length, replace=True)
            path = initial_value * np.cumprod(1.0 + sampled)
            paths.append(path)
            total_returns.append(float(path[-1] / initial_value - 1.0))
            drawdowns.append(_max_drawdown(path))
            sharpes.append(_sharpe(sampled))

        realized_path = initial_value * np.cumprod(1.0 + returns.to_numpy(dtype=float))
        realized_total_return = float(realized_path[-1] / initial_value - 1.0)
        realized_max_drawdown = _max_drawdown(realized_path)
        realized_sharpe = _sharpe(returns.to_numpy(dtype=float))
        realized_return_percentile = float((np.asarray(total_returns) <= realized_total_return).mean())

        lower_q = (1.0 - self.confidence_level) / 2.0
        upper_q = 1.0 - lower_q
        summary = {
            "return_mean": float(np.mean(total_returns)),
            "return_median": float(np.median(total_returns)),
            "return_p05": float(np.quantile(total_returns, lower_q)),
            "return_p95": float(np.quantile(total_returns, upper_q)),
            "drawdown_mean": float(np.mean(drawdowns)),
            "drawdown_median": float(np.median(drawdowns)),
            "drawdown_p05": float(np.quantile(drawdowns, lower_q)),
            "drawdown_p95": float(np.quantile(drawdowns, upper_q)),
            "sharpe_mean": float(np.mean(sharpes)),
            "sharpe_median": float(np.median(sharpes)),
            "sharpe_p05": float(np.quantile(sharpes, lower_q)),
            "sharpe_p95": float(np.quantile(sharpes, upper_q)),
        }
        return_distribution = pd.DataFrame({"simulation": range(sample_count), "total_return": total_returns})
        drawdown_distribution = pd.DataFrame({"simulation": range(sample_count), "max_drawdown": drawdowns})
        sharpe_distribution = pd.DataFrame({"simulation": range(sample_count), "sharpe": sharpes})
        histogram_data = {
            "return": _histogram_frame(total_returns),
            "drawdown": _histogram_frame(drawdowns),
            "sharpe": _histogram_frame(sharpes),
        }
        confidence_band = _confidence_band(paths, returns.index, confidence_level=self.confidence_level)
        warnings: list[str] = []
        if self.seed is not None:
            warnings.append(f"seed={self.seed}")

        return MonteCarloResult(
            simulation_count=sample_count,
            confidence_level=self.confidence_level,
            realized_total_return=realized_total_return,
            realized_max_drawdown=realized_max_drawdown,
            realized_sharpe=realized_sharpe,
            realized_return_percentile=realized_return_percentile,
            summary=summary,
            return_distribution=return_distribution,
            drawdown_distribution=drawdown_distribution,
            sharpe_distribution=sharpe_distribution,
            histogram_data=histogram_data,
            confidence_band=confidence_band,
            warnings=warnings,
        )


def _extract_returns(returns_or_equity: pd.Series | pd.DataFrame) -> pd.Series:
    if isinstance(returns_or_equity, pd.Series):
        series = pd.to_numeric(returns_or_equity, errors="coerce")
    else:
        frame = returns_or_equity.copy()
        if "returns" in frame.columns:
            series = pd.to_numeric(frame["returns"], errors="coerce")
        elif "value" in frame.columns:
            values = pd.to_numeric(frame["value"], errors="coerce")
            series = values.pct_change()
        else:
            series = pd.Series(dtype=float)
    return series.replace([np.inf, -np.inf], np.nan).dropna().astype(float)


def _max_drawdown(path: Sequence[float]) -> float:
    series = pd.Series(path, dtype=float)
    drawdown = series / series.cummax() - 1.0
    return float(drawdown.min()) if not drawdown.empty else 0.0


def _sharpe(returns: Sequence[float]) -> float:
    series = pd.Series(returns, dtype=float)
    if series.empty:
        return 0.0
    std = float(series.std(ddof=0))
    if std == 0:
        return 0.0
    return float(series.mean() / std * np.sqrt(252))


def _histogram_frame(values: Sequence[float], bins: int = 20) -> pd.DataFrame:
    if len(values) == 0:
        return pd.DataFrame(columns=["bin_left", "bin_right", "count"])
    counts, edges = np.histogram(values, bins=bins)
    return pd.DataFrame({"bin_left": edges[:-1], "bin_right": edges[1:], "count": counts})


def _confidence_band(paths: list[np.ndarray], index: pd.Index, *, confidence_level: float) -> pd.DataFrame:
    if not paths:
        return pd.DataFrame(columns=["step", "lower", "median", "upper"])
    stacked = np.vstack(paths)
    lower_q = (1.0 - float(confidence_level)) / 2.0
    upper_q = 1.0 - lower_q
    return pd.DataFrame(
        {
            "step": range(stacked.shape[1]),
            "lower": np.quantile(stacked, lower_q, axis=0),
            "median": np.quantile(stacked, 0.5, axis=0),
            "upper": np.quantile(stacked, upper_q, axis=0),
            "date": [pd.Timestamp(index[min(i, len(index) - 1)]).strftime("%Y-%m-%d") for i in range(stacked.shape[1])],
        }
    )
