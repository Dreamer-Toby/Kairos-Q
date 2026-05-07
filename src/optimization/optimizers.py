from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from src.optimization.base import OptimizationConstraints, PortfolioOptimizer, _series_from_array


class EqualWeightOptimizer(PortfolioOptimizer):
    optimizer_id = "equal_weight"

    def optimize(
        self,
        expected_returns: pd.Series | None,
        cov_matrix: pd.DataFrame,
        constraints: OptimizationConstraints | dict[str, object] | None = None,
    ) -> pd.Series:
        _, covariance = self._prepare_inputs(expected_returns, cov_matrix)
        parsed = self._constraints(constraints)
        symbols = list(covariance.index)
        weights = np.repeat(1.0 / len(symbols), len(symbols))
        lower, upper = zip(*self._bounds(symbols, parsed))
        clipped = np.clip(weights, np.array(lower), np.array(upper))
        return _series_from_array(clipped, symbols)


class MinVarianceOptimizer(PortfolioOptimizer):
    optimizer_id = "min_variance"

    def optimize(
        self,
        expected_returns: pd.Series | None,
        cov_matrix: pd.DataFrame,
        constraints: OptimizationConstraints | dict[str, object] | None = None,
    ) -> pd.Series:
        _, covariance = self._prepare_inputs(expected_returns, cov_matrix)
        parsed = self._constraints(constraints)
        symbols = list(covariance.index)
        matrix = covariance.to_numpy(dtype=float)

        def objective(weights: np.ndarray) -> float:
            return float(weights @ matrix @ weights)

        return _solve(objective, symbols, parsed, self)


class RiskParityOptimizer(PortfolioOptimizer):
    optimizer_id = "risk_parity"

    def optimize(
        self,
        expected_returns: pd.Series | None,
        cov_matrix: pd.DataFrame,
        constraints: OptimizationConstraints | dict[str, object] | None = None,
    ) -> pd.Series:
        _, covariance = self._prepare_inputs(expected_returns, cov_matrix)
        parsed = self._constraints(constraints)
        symbols = list(covariance.index)
        matrix = covariance.to_numpy(dtype=float)

        def objective(weights: np.ndarray) -> float:
            portfolio_variance = float(weights @ matrix @ weights)
            if portfolio_variance <= 0:
                return 1e6
            marginal = matrix @ weights
            risk_contrib = weights * marginal / portfolio_variance
            target = np.repeat(1.0 / len(weights), len(weights))
            return float(np.sum((risk_contrib - target) ** 2))

        return _solve(objective, symbols, parsed, self)


class MaxSharpeOptimizer(PortfolioOptimizer):
    optimizer_id = "max_sharpe"

    def optimize(
        self,
        expected_returns: pd.Series | None,
        cov_matrix: pd.DataFrame,
        constraints: OptimizationConstraints | dict[str, object] | None = None,
    ) -> pd.Series:
        returns, covariance = self._prepare_inputs(expected_returns, cov_matrix)
        parsed = self._constraints(constraints)
        symbols = list(covariance.index)
        matrix = covariance.to_numpy(dtype=float)
        mu = returns.to_numpy(dtype=float)

        def objective(weights: np.ndarray) -> float:
            volatility = float(np.sqrt(max(weights @ matrix @ weights, 0.0)))
            if volatility <= 0:
                return 1e6
            return -float(weights @ mu) / volatility

        return _solve(objective, symbols, parsed, self)


def get_optimizer(optimizer_id: str) -> PortfolioOptimizer:
    normalized = str(optimizer_id).strip().lower()
    mapping: dict[str, type[PortfolioOptimizer]] = {
        EqualWeightOptimizer.optimizer_id: EqualWeightOptimizer,
        MinVarianceOptimizer.optimizer_id: MinVarianceOptimizer,
        RiskParityOptimizer.optimizer_id: RiskParityOptimizer,
        MaxSharpeOptimizer.optimizer_id: MaxSharpeOptimizer,
    }
    try:
        return mapping[normalized]()
    except KeyError as exc:
        raise KeyError(f"未知组合优化器: {optimizer_id}") from exc


def optimizer_ids() -> list[str]:
    return ["equal_weight", "min_variance", "risk_parity", "max_sharpe"]


def _solve(
    objective: object,
    symbols: list[str],
    constraints: OptimizationConstraints,
    optimizer: PortfolioOptimizer,
) -> pd.Series:
    initial = optimizer._initial_weights(symbols, constraints)
    result = minimize(
        objective,
        initial,
        method="SLSQP",
        bounds=optimizer._bounds(symbols, constraints),
        constraints=optimizer._scipy_constraints(symbols, constraints),
        options={"maxiter": 500, "ftol": 1e-10, "disp": False},
    )
    if not result.success:
        return optimizer._fallback_weights(symbols, constraints)
    return _series_from_array(np.asarray(result.x, dtype=float), symbols)
