from __future__ import annotations

import numpy as np
import pandas as pd

from src.optimization import (
    EqualWeightOptimizer,
    MaxSharpeOptimizer,
    MinVarianceOptimizer,
    OptimizationConstraints,
    RiskParityOptimizer,
    get_optimizer,
    ledoit_wolf_shrinkage,
    optimizer_ids,
    returns_from_prices,
    sample_covariance,
)


def _covariance() -> pd.DataFrame:
    return pd.DataFrame(
        [[0.04, 0.002, 0.001], [0.002, 0.09, 0.003], [0.001, 0.003, 0.16]],
        index=["AAA", "BBB", "CCC"],
        columns=["AAA", "BBB", "CCC"],
    )


def _returns() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "AAA": [0.01, 0.02, -0.01, 0.01],
            "BBB": [0.02, -0.01, 0.01, 0.0],
            "CCC": [-0.01, 0.0, 0.02, 0.01],
        }
    )


def test_equal_weight_optimizer_returns_equal_weights() -> None:
    weights = EqualWeightOptimizer().optimize(None, _covariance())

    assert weights.round(6).tolist() == [0.333333, 0.333333, 0.333333]
    assert round(float(weights.sum()), 6) == 1.0


def test_min_variance_optimizer_prefers_lower_variance_asset() -> None:
    weights = MinVarianceOptimizer().optimize(None, _covariance())

    assert round(float(weights.sum()), 6) == 1.0
    assert (weights >= 0).all()
    assert weights["AAA"] > weights["CCC"]


def test_risk_parity_optimizer_balances_risk_contributions() -> None:
    cov = _covariance()
    weights = RiskParityOptimizer().optimize(None, cov)
    matrix = cov.to_numpy(dtype=float)
    variance = float(weights.to_numpy() @ matrix @ weights.to_numpy())
    contributions = weights.to_numpy() * (matrix @ weights.to_numpy()) / variance

    assert round(float(weights.sum()), 6) == 1.0
    assert contributions.max() - contributions.min() < 0.05


def test_max_sharpe_optimizer_allocates_more_to_best_return_asset() -> None:
    expected = pd.Series({"AAA": 0.02, "BBB": 0.08, "CCC": 0.01})

    weights = MaxSharpeOptimizer().optimize(expected, _covariance())

    assert round(float(weights.sum()), 6) == 1.0
    assert weights["BBB"] > weights["CCC"]


def test_optimizer_respects_max_weight_constraint() -> None:
    expected = pd.Series({"AAA": 0.10, "BBB": 0.02, "CCC": 0.01})

    weights = MaxSharpeOptimizer().optimize(expected, _covariance(), OptimizationConstraints(max_weight=0.6))

    assert round(float(weights.sum()), 6) == 1.0
    assert weights.max() <= 0.600001


def test_optimizer_respects_long_only_constraint() -> None:
    expected = pd.Series({"AAA": 0.10, "BBB": -0.20, "CCC": 0.01})

    weights = MaxSharpeOptimizer().optimize(expected, _covariance(), {"long_only": True})

    assert (weights >= -1e-9).all()


def test_optimizer_ids_and_factory() -> None:
    ids = optimizer_ids()

    assert "risk_parity" in ids
    assert isinstance(get_optimizer("min_variance"), MinVarianceOptimizer)


def test_sample_covariance_returns_symmetric_matrix() -> None:
    cov = sample_covariance(_returns())

    assert cov.shape == (3, 3)
    assert np.allclose(cov, cov.T)


def test_ledoit_wolf_shrinkage_returns_stable_covariance() -> None:
    cov = ledoit_wolf_shrinkage(_returns())

    assert cov.shape == (3, 3)
    assert (np.diag(cov) >= 0).all()
    assert np.allclose(cov, cov.T)


def test_returns_from_prices_builds_return_matrix() -> None:
    dates = pd.date_range("2024-01-01", periods=4, freq="D")
    market_data = {
        "AAA": pd.DataFrame({"close": [10.0, 11.0, 12.0, 13.0]}, index=dates),
        "BBB": pd.DataFrame({"close": [20.0, 21.0, 19.0, 22.0]}, index=dates),
    }

    returns = returns_from_prices(market_data, lookback=3, current_date=pd.Timestamp("2024-01-04"))

    assert returns.shape == (3, 2)
    assert round(float(returns.iloc[0]["AAA"]), 6) == 0.1
