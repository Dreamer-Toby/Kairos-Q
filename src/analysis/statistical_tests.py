from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats


@dataclass(frozen=True)
class StatisticalTestResult:
    test_type: str
    t_statistic: float | None
    p_value: float | None
    confidence_interval: tuple[float | None, float | None]
    significant_5pct: bool
    significant_1pct: bool
    sample_size: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_type": self.test_type,
            "t_statistic": self.t_statistic,
            "p_value": self.p_value,
            "confidence_interval_low": self.confidence_interval[0],
            "confidence_interval_high": self.confidence_interval[1],
            "significant_5pct": self.significant_5pct,
            "significant_1pct": self.significant_1pct,
            "sample_size": self.sample_size,
        }


def strategy_significance_test(
    strategy_returns: pd.Series | list[float],
    benchmark_returns: pd.Series | list[float] | None = None,
    *,
    alpha: float = 0.05,
) -> StatisticalTestResult:
    strategy = _clean_returns(strategy_returns)
    if benchmark_returns is None:
        sample = strategy
        test_type = "one_sample_t_test"
    else:
        benchmark = _clean_returns(benchmark_returns)
        aligned = pd.concat([strategy, benchmark], axis=1).dropna()
        sample = aligned.iloc[:, 0] - aligned.iloc[:, 1] if not aligned.empty else pd.Series(dtype="float64")
        test_type = "paired_t_test"
    if len(sample) < 2:
        return StatisticalTestResult(test_type, None, None, (None, None), False, False, int(len(sample)))
    t_stat, p_value = stats.ttest_1samp(sample, popmean=0.0, nan_policy="omit")
    ci = _confidence_interval(sample, alpha=alpha)
    p = float(p_value) if pd.notna(p_value) else None
    return StatisticalTestResult(
        test_type=test_type,
        t_statistic=float(t_stat) if pd.notna(t_stat) else None,
        p_value=p,
        confidence_interval=ci,
        significant_5pct=bool(p is not None and p < 0.05),
        significant_1pct=bool(p is not None and p < 0.01),
        sample_size=int(len(sample)),
    )


def bootstrap_significance(
    strategy_returns: pd.Series | list[float],
    *,
    n_bootstrap: int = 1000,
    seed: int = 42,
) -> dict[str, Any]:
    returns = _clean_returns(strategy_returns)
    if returns.empty:
        return {"p_value": None, "observed_mean": None, "confidence_interval_low": None, "confidence_interval_high": None, "significant_5pct": False}
    rng = np.random.default_rng(seed)
    values = returns.to_numpy(dtype=float)
    sampled_means = np.array([rng.choice(values, size=len(values), replace=True).mean() for _ in range(int(n_bootstrap))])
    observed = float(values.mean())
    centered = sampled_means - observed
    p_value = float(np.mean(np.abs(centered) >= abs(observed)))
    low, high = np.quantile(sampled_means, [0.025, 0.975])
    return {
        "p_value": p_value,
        "observed_mean": observed,
        "confidence_interval_low": float(low),
        "confidence_interval_high": float(high),
        "significant_5pct": bool(p_value < 0.05),
        "bootstrap_samples": int(n_bootstrap),
    }


def _clean_returns(values: pd.Series | list[float]) -> pd.Series:
    series = pd.Series(values, dtype="float64") if not isinstance(values, pd.Series) else values.copy()
    return pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()


def _confidence_interval(sample: pd.Series, *, alpha: float) -> tuple[float | None, float | None]:
    if len(sample) < 2:
        return None, None
    mean = float(sample.mean())
    sem = float(stats.sem(sample))
    if sem == 0 or pd.isna(sem):
        return mean, mean
    delta = float(stats.t.ppf(1.0 - alpha / 2.0, df=len(sample) - 1) * sem)
    return mean - delta, mean + delta
