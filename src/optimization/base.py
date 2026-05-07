from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class OptimizationConstraints:
    min_weight: float = 0.0
    max_weight: float = 1.0
    long_only: bool = True
    current_weights: pd.Series | Mapping[str, float] | None = None
    max_turnover: float | None = None


class PortfolioOptimizer(ABC):
    """Base class for portfolio optimizers.

    Optimizers only turn forecasts and covariance into target weights. They do
    not place orders and do not bypass the risk layer.
    """

    optimizer_id = "base"

    @abstractmethod
    def optimize(
        self,
        expected_returns: pd.Series | None,
        cov_matrix: pd.DataFrame,
        constraints: OptimizationConstraints | Mapping[str, object] | None = None,
    ) -> pd.Series:
        """Return target weights indexed by symbol."""

    def _prepare_inputs(
        self,
        expected_returns: pd.Series | None,
        cov_matrix: pd.DataFrame,
    ) -> tuple[pd.Series, pd.DataFrame]:
        covariance = _clean_covariance(cov_matrix)
        symbols = list(covariance.index.astype(str))
        if expected_returns is None:
            returns = pd.Series(0.0, index=symbols, dtype="float64")
        else:
            returns = pd.to_numeric(expected_returns, errors="coerce").reindex(symbols).fillna(0.0)
            returns.index = symbols
        covariance.index = symbols
        covariance.columns = symbols
        return returns, covariance

    def _constraints(self, constraints: OptimizationConstraints | Mapping[str, object] | None) -> OptimizationConstraints:
        if constraints is None:
            return OptimizationConstraints()
        if isinstance(constraints, OptimizationConstraints):
            return constraints
        return OptimizationConstraints(**dict(constraints))

    def _bounds(self, symbols: list[str], constraints: OptimizationConstraints) -> list[tuple[float, float]]:
        lower = max(float(constraints.min_weight), 0.0) if constraints.long_only else float(constraints.min_weight)
        upper = float(constraints.max_weight)
        return [(lower, upper) for _ in symbols]

    def _initial_weights(self, symbols: list[str], constraints: OptimizationConstraints) -> np.ndarray:
        if constraints.current_weights is not None:
            current = pd.Series(constraints.current_weights, dtype="float64").reindex(symbols).fillna(0.0)
            if current.sum() > 0:
                initial = current / current.sum()
            else:
                initial = pd.Series(1.0 / len(symbols), index=symbols)
        else:
            initial = pd.Series(1.0 / len(symbols), index=symbols)
        lower, upper = zip(*self._bounds(symbols, constraints))
        clipped = np.clip(initial.to_numpy(dtype=float), np.array(lower), np.array(upper))
        return _normalize_array(clipped, fallback_size=len(symbols))

    def _scipy_constraints(self, symbols: list[str], constraints: OptimizationConstraints) -> list[dict[str, object]]:
        items: list[dict[str, object]] = [{"type": "eq", "fun": lambda weights: float(np.sum(weights) - 1.0)}]
        if constraints.max_turnover is not None and constraints.current_weights is not None:
            current = pd.Series(constraints.current_weights, dtype="float64").reindex(symbols).fillna(0.0).to_numpy()
            max_turnover = float(constraints.max_turnover)
            items.append({"type": "ineq", "fun": lambda weights, current=current, max_turnover=max_turnover: max_turnover - float(np.sum(np.abs(weights - current)))})
        return items

    def _fallback_weights(self, symbols: list[str], constraints: OptimizationConstraints) -> pd.Series:
        initial = self._initial_weights(symbols, constraints)
        return _series_from_array(initial, symbols)


def _clean_covariance(cov_matrix: pd.DataFrame) -> pd.DataFrame:
    if cov_matrix is None or cov_matrix.empty:
        raise ValueError("cov_matrix 不能为空")
    covariance = cov_matrix.copy()
    covariance.index = covariance.index.astype(str)
    covariance.columns = covariance.columns.astype(str)
    common = [symbol for symbol in covariance.index if symbol in covariance.columns]
    if not common:
        raise ValueError("cov_matrix 缺少可对齐的资产")
    covariance = covariance.loc[common, common].apply(pd.to_numeric, errors="coerce").fillna(0.0)
    covariance = (covariance + covariance.T) / 2.0
    diagonal_floor = 1e-10
    for symbol in common:
        if covariance.loc[symbol, symbol] <= 0:
            covariance.loc[symbol, symbol] = diagonal_floor
    return covariance


def _normalize_array(weights: np.ndarray, fallback_size: int) -> np.ndarray:
    values = np.asarray(weights, dtype=float)
    values = np.where(np.isfinite(values), values, 0.0)
    total = float(values.sum())
    if abs(total) < 1e-12:
        return np.repeat(1.0 / fallback_size, fallback_size)
    return values / total


def _series_from_array(weights: np.ndarray, symbols: list[str]) -> pd.Series:
    normalized = _normalize_array(weights, fallback_size=len(symbols))
    result = pd.Series(normalized, index=symbols, dtype="float64")
    result[np.abs(result) < 1e-12] = 0.0
    return result / result.sum() if result.sum() else result
