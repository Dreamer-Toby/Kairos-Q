from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class AttributionResult:
    total_excess_return: float
    allocation_effect: float
    selection_effect: float
    interaction_effect: float
    detail: pd.DataFrame
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_excess_return": self.total_excess_return,
            "allocation_effect": self.allocation_effect,
            "selection_effect": self.selection_effect,
            "interaction_effect": self.interaction_effect,
            "warnings": self.warnings,
        }


def brinson_attribution(
    portfolio_weights: pd.DataFrame,
    benchmark_weights: pd.DataFrame | None,
    asset_returns: pd.DataFrame,
    benchmark_asset_returns: pd.DataFrame | None = None,
) -> AttributionResult:
    warnings: list[str] = []
    if portfolio_weights is None or portfolio_weights.empty or asset_returns is None or asset_returns.empty:
        return AttributionResult(0.0, 0.0, 0.0, 0.0, pd.DataFrame(), ["missing_portfolio_or_returns"])
    weights = _wide(portfolio_weights)
    returns = _wide(asset_returns)
    if benchmark_weights is None or benchmark_weights.empty:
        warnings.append("missing_benchmark_weights")
        benchmark = pd.DataFrame(1.0 / len(weights.columns), index=weights.index, columns=weights.columns)
    else:
        benchmark = _wide(benchmark_weights)
    benchmark_returns = _wide(benchmark_asset_returns) if benchmark_asset_returns is not None and not benchmark_asset_returns.empty else returns
    common_dates = weights.index.intersection(benchmark.index).intersection(returns.index).intersection(benchmark_returns.index)
    common_symbols = [symbol for symbol in weights.columns if symbol in benchmark.columns and symbol in returns.columns and symbol in benchmark_returns.columns]
    if len(common_dates) == 0 or not common_symbols:
        return AttributionResult(0.0, 0.0, 0.0, 0.0, pd.DataFrame(), [*warnings, "no_common_dates_or_symbols"])
    weights = weights.loc[common_dates, common_symbols].fillna(0.0)
    benchmark = benchmark.loc[common_dates, common_symbols].fillna(0.0)
    returns = returns.loc[common_dates, common_symbols].fillna(0.0)
    benchmark_returns = benchmark_returns.loc[common_dates, common_symbols].fillna(0.0)
    allocation = ((weights - benchmark) * benchmark_returns).sum(axis=1)
    selection = (benchmark * (returns - benchmark_returns)).sum(axis=1)
    interaction = ((weights - benchmark) * (returns - benchmark_returns)).sum(axis=1)
    portfolio_return = (weights * returns).sum(axis=1)
    benchmark_return = (benchmark * benchmark_returns).sum(axis=1)
    detail = pd.DataFrame(
        {
            "date": common_dates,
            "portfolio_return": portfolio_return.values,
            "benchmark_return": benchmark_return.values,
            "excess_return": (portfolio_return - benchmark_return).values,
            "allocation_effect": allocation.values,
            "selection_effect": selection.values,
            "interaction_effect": interaction.values,
        }
    )
    return AttributionResult(
        total_excess_return=float(detail["excess_return"].sum()),
        allocation_effect=float(detail["allocation_effect"].sum()),
        selection_effect=float(detail["selection_effect"].sum()),
        interaction_effect=float(detail["interaction_effect"].sum()),
        detail=detail,
        warnings=warnings,
    )


def _wide(frame: pd.DataFrame) -> pd.DataFrame:
    result = frame.copy()
    if {"date", "symbol", "weight"}.issubset(result.columns):
        result = result.pivot_table(index="date", columns="symbol", values="weight", aggfunc="last")
    elif {"date", "symbol", "return"}.issubset(result.columns):
        result = result.pivot_table(index="date", columns="symbol", values="return", aggfunc="last")
    elif "date" in result.columns:
        result = result.set_index("date")
    result.index = pd.to_datetime(result.index, errors="coerce")
    result = result[~result.index.isna()].sort_index()
    return result.apply(pd.to_numeric, errors="coerce")
