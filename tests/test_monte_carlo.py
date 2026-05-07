from __future__ import annotations

import pandas as pd
import pytest

from src.analysis.monte_carlo import MonteCarloSimulator


def _returns() -> pd.Series:
    return pd.Series(
        [0.01, -0.02, 0.015, 0.005, -0.004, 0.02],
        index=pd.date_range("2024-01-01", periods=6, freq="D"),
    )


def test_monte_carlo_bootstrap_generates_distributions() -> None:
    result = MonteCarloSimulator(simulations=100, seed=42).simulate(_returns())

    assert result.simulation_count == 100
    assert not result.return_distribution.empty
    assert "return_mean" in result.summary


def test_monte_carlo_seed_is_reproducible() -> None:
    first = MonteCarloSimulator(simulations=50, seed=7).simulate(_returns())
    second = MonteCarloSimulator(simulations=50, seed=7).simulate(_returns())

    pd.testing.assert_frame_equal(first.return_distribution, second.return_distribution)
    pd.testing.assert_frame_equal(first.confidence_band, second.confidence_band)


def test_monte_carlo_confidence_level_changes_band_width() -> None:
    wide = MonteCarloSimulator(simulations=200, confidence_level=0.95, seed=11).simulate(_returns())
    narrow = MonteCarloSimulator(simulations=200, confidence_level=0.90, seed=11).simulate(_returns())

    assert (narrow.confidence_band["lower"] >= wide.confidence_band["lower"]).all()
    assert (narrow.confidence_band["upper"] <= wide.confidence_band["upper"]).all()


def test_monte_carlo_realized_percentile_is_bounded() -> None:
    result = MonteCarloSimulator(simulations=50, seed=3).simulate(_returns())

    assert 0.0 <= result.realized_return_percentile <= 1.0


def test_monte_carlo_rejects_empty_returns() -> None:
    with pytest.raises(ValueError):
        MonteCarloSimulator(simulations=10, seed=1).simulate(pd.Series(dtype=float))
