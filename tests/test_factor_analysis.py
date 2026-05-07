from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.analysis.factor_analysis import (
    analyze_ic,
    compute_factor_panel,
    compute_forward_returns_from_prices,
    compute_ic_series,
    factor_correlation_matrix,
    factor_decay,
    quantile_analysis,
    summarize_ic,
)
from src.data.db import MarketDB
from src.factors import MomentumFactor


def _factor_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "AAA": [1.0, 2.0, 3.0],
            "BBB": [2.0, 3.0, 4.0],
            "CCC": [3.0, 4.0, 5.0],
        },
        index=pd.date_range("2024-01-01", periods=3, freq="D"),
    )


def _price_dict() -> dict[str, pd.DataFrame]:
    dates = pd.date_range("2024-01-01", periods=6, freq="D")
    return {
        "AAA": pd.DataFrame({"close": [10, 11, 12, 13, 14, 15], "open": 1, "high": 1, "low": 1, "volume": 100}, index=dates),
        "BBB": pd.DataFrame({"close": [10, 12, 14, 16, 18, 20], "open": 1, "high": 1, "low": 1, "volume": 100}, index=dates),
        "CCC": pd.DataFrame({"close": [10, 13, 16, 19, 22, 25], "open": 1, "high": 1, "low": 1, "volume": 100}, index=dates),
    }


def test_compute_rank_ic_series_for_perfect_ordering() -> None:
    factors = _factor_frame()
    returns = _factor_frame() / 10

    ic = compute_ic_series(factors, returns, method="rank")

    assert ic.tolist() == [1.0, 1.0, 1.0]


def test_compute_normal_ic_series() -> None:
    factors = _factor_frame()
    returns = factors * 2

    ic = compute_ic_series(factors, returns, method="normal")

    assert ic.round(6).tolist() == [1.0, 1.0, 1.0]


def test_summarize_ic_returns_ir_and_win_rate() -> None:
    summary = summarize_ic(pd.Series([0.2, -0.1, 0.3]))

    assert summary["count"] == 3
    assert round(summary["ic_win_rate"], 6) == round(2 / 3, 6)
    assert summary["ir"] is not None


def test_analyze_ic_returns_series_and_summary() -> None:
    result = analyze_ic(_factor_frame(), _factor_frame(), method="rank")

    assert not result.ic_series.empty
    assert result.summary["ic_mean"] == 1.0


def test_quantile_analysis_outputs_group_returns_and_long_short() -> None:
    factors = _factor_frame()
    returns = factors / 100

    result = quantile_analysis(factors, returns, n_groups=3)

    assert result.group_returns["quantile"].tolist() == [1, 2, 3]
    assert result.long_short_return is not None
    assert result.long_short_return > 0
    assert result.monotonic is True


def test_compute_forward_returns_from_prices() -> None:
    returns = compute_forward_returns_from_prices(_price_dict(), horizon=1)

    assert round(float(returns.loc["2024-01-01", "AAA"]), 6) == 0.1
    assert pd.isna(returns.iloc[-1]["AAA"])


def test_factor_decay_returns_lag_summary() -> None:
    prices = _price_dict()
    factors = _factor_frame()

    decay = factor_decay(factors, prices, max_lag=3)

    assert decay["lag"].tolist() == [1, 2, 3]
    assert "ic_mean" in decay.columns


def test_factor_correlation_matrix_aligns_factor_panels() -> None:
    factors = _factor_frame()

    correlation = factor_correlation_matrix({"f1": factors, "f2": factors * 2})

    assert correlation.loc["f1", "f2"] == 1.0


def test_compute_factor_panel_can_cache_values_in_duckdb(tmp_path: Path) -> None:
    prices = _price_dict()
    db = MarketDB(tmp_path / "market.duckdb")
    factor = MomentumFactor(window=1)
    dates = pd.date_range("2024-01-02", periods=2, freq="D")

    panel = compute_factor_panel(factor, prices, dates, use_cache=True, market_db=db)
    cached = db.load_factor_values(factor.spec.factor_id, factor.params_hash)

    assert not panel.empty
    assert len(cached) == 6
