from __future__ import annotations

from math import erf, sqrt
from typing import Any, Sequence

import numpy as np
import pandas as pd


def bonferroni_correction(p_values: Sequence[float], alpha: float = 0.05) -> pd.DataFrame:
    """Return Bonferroni-adjusted p-values and significance decisions."""
    p = _clean_p_values(p_values)
    n = max(len(p), 1)
    adjusted = np.minimum(p * n, 1.0)
    return pd.DataFrame(
        {
            "p_value": p,
            "adjusted_p_value": adjusted,
            "alpha": float(alpha),
            "adjusted_alpha": float(alpha) / n,
            "significant": adjusted <= float(alpha),
        }
    )


def fdr_correction(p_values: Sequence[float], alpha: float = 0.05) -> pd.DataFrame:
    """Benjamini-Hochberg FDR control, preserving the input order."""
    p = _clean_p_values(p_values)
    n = len(p)
    if n == 0:
        return pd.DataFrame(columns=["p_value", "rank", "adjusted_p_value", "alpha", "significant"])
    order = np.argsort(p, kind="mergesort")
    sorted_p = p[order]
    ranks = np.arange(1, n + 1, dtype=float)
    raw_adjusted = sorted_p * n / ranks
    adjusted_sorted = np.minimum.accumulate(raw_adjusted[::-1])[::-1]
    adjusted_sorted = np.minimum(adjusted_sorted, 1.0)
    significant_sorted = sorted_p <= ranks / n * float(alpha)

    adjusted = np.empty(n, dtype=float)
    rank_values = np.empty(n, dtype=int)
    significant = np.empty(n, dtype=bool)
    adjusted[order] = adjusted_sorted
    rank_values[order] = ranks.astype(int)
    significant[order] = significant_sorted
    return pd.DataFrame(
        {
            "p_value": p,
            "rank": rank_values,
            "adjusted_p_value": adjusted,
            "alpha": float(alpha),
            "significant": significant,
        }
    )


def deflated_sharpe_ratio(
    sharpe: float,
    num_trials: int,
    *,
    observations: int = 252,
    skewness: float = 0.0,
    kurtosis: float = 3.0,
    benchmark_sharpe: float = 0.0,
) -> float:
    """
    Conservative probability that Sharpe remains significant after multiple trials.

    This is a lightweight daily-research approximation inspired by Bailey & Lopez de Prado:
    estimate Sharpe's standard error, compute a one-sided p-value, and deflate it by
    the number of tried parameter combinations.
    """
    sr = float(sharpe)
    trials = max(int(num_trials), 1)
    obs = max(int(observations), 2)
    variance_term = 1.0 - float(skewness) * sr + ((float(kurtosis) - 1.0) / 4.0) * sr * sr
    standard_error = sqrt(max(variance_term, 1e-12) / max(obs - 1, 1))
    z_score = (sr - float(benchmark_sharpe)) / standard_error
    p_value = 1.0 - _normal_cdf(z_score)
    adjusted_p = min(max(p_value * trials, 0.0), 1.0)
    return float(1.0 - adjusted_p)


def estimate_sharpe_p_values(sharpes: Sequence[Any], observations: int = 252) -> pd.Series:
    """Approximate one-sided p-values for Sharpe > 0 using a normal approximation."""
    values = pd.to_numeric(pd.Series(list(sharpes)), errors="coerce").fillna(0.0)
    obs = max(int(observations), 2)
    z_scores = values.astype(float) * sqrt(obs)
    p_values = z_scores.apply(lambda value: 1.0 - _normal_cdf(float(value)))
    return p_values.clip(lower=0.0, upper=1.0)


def build_multiple_testing_frame(
    frame: pd.DataFrame,
    *,
    sharpe_column: str = "sharpe",
    alpha: float = 0.05,
    observations: int = 252,
) -> pd.DataFrame:
    """Annotate a batch summary with approximate p-values and correction decisions."""
    if frame.empty or sharpe_column not in frame.columns:
        return pd.DataFrame()
    result = frame.copy().reset_index(drop=True)
    p_values = estimate_sharpe_p_values(result[sharpe_column], observations=observations)
    bonferroni = bonferroni_correction(p_values.tolist(), alpha=alpha)
    fdr = fdr_correction(p_values.tolist(), alpha=alpha)
    result["sharpe_p_value"] = p_values.values
    result["bonferroni_adjusted_p_value"] = bonferroni["adjusted_p_value"].values
    result["bonferroni_significant"] = bonferroni["significant"].values
    result["fdr_adjusted_p_value"] = fdr["adjusted_p_value"].values
    result["fdr_significant"] = fdr["significant"].values
    return result


def _clean_p_values(p_values: Sequence[float]) -> np.ndarray:
    series = pd.to_numeric(pd.Series(list(p_values), dtype="object"), errors="coerce").fillna(1.0)
    return series.clip(lower=0.0, upper=1.0).astype(float).to_numpy()


def _normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + erf(float(value) / sqrt(2.0)))
