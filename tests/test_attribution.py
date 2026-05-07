from __future__ import annotations

import pandas as pd

from src.analysis.attribution import brinson_attribution, industry_brinson_attribution


def test_brinson_attribution_allocation_effect_matches_excess_return() -> None:
    weights = pd.DataFrame({"AAA": [0.7], "BBB": [0.3]}, index=[pd.Timestamp("2024-01-02")])
    benchmark = pd.DataFrame({"AAA": [0.5], "BBB": [0.5]}, index=[pd.Timestamp("2024-01-02")])
    returns = pd.DataFrame({"AAA": [0.10], "BBB": [0.00]}, index=[pd.Timestamp("2024-01-02")])

    result = brinson_attribution(weights, benchmark, returns)

    assert round(result.total_excess_return, 6) == 0.02
    assert round(result.allocation_effect, 6) == 0.02
    assert result.selection_effect == 0.0


def test_brinson_attribution_selection_effect_with_benchmark_asset_returns() -> None:
    weights = pd.DataFrame({"AAA": [0.5]}, index=[pd.Timestamp("2024-01-02")])
    benchmark = pd.DataFrame({"AAA": [0.5]}, index=[pd.Timestamp("2024-01-02")])
    returns = pd.DataFrame({"AAA": [0.10]}, index=[pd.Timestamp("2024-01-02")])
    benchmark_returns = pd.DataFrame({"AAA": [0.04]}, index=[pd.Timestamp("2024-01-02")])

    result = brinson_attribution(weights, benchmark, returns, benchmark_returns)

    assert round(result.selection_effect, 6) == 0.03
    assert round(result.total_excess_return, 6) == 0.03


def test_brinson_attribution_handles_missing_benchmark_weights() -> None:
    weights = pd.DataFrame({"AAA": [1.0]}, index=[pd.Timestamp("2024-01-02")])
    returns = pd.DataFrame({"AAA": [0.10]}, index=[pd.Timestamp("2024-01-02")])

    result = brinson_attribution(weights, None, returns)

    assert "missing_benchmark_weights" in result.warnings
    assert result.detail.shape[0] == 1


def test_brinson_attribution_returns_warning_for_empty_input() -> None:
    result = brinson_attribution(pd.DataFrame(), pd.DataFrame(), pd.DataFrame())

    assert result.detail.empty
    assert "missing_portfolio_or_returns" in result.warnings


def test_industry_brinson_attribution_groups_effects_by_industry() -> None:
    weights = pd.DataFrame({"AAA": [0.7], "BBB": [0.3]}, index=[pd.Timestamp("2024-01-02")])
    benchmark = pd.DataFrame({"AAA": [0.5], "BBB": [0.5]}, index=[pd.Timestamp("2024-01-02")])
    returns = pd.DataFrame({"AAA": [0.10], "BBB": [0.00]}, index=[pd.Timestamp("2024-01-02")])
    industry_map = {"AAA": "金融", "BBB": "消费"}

    result = industry_brinson_attribution(weights, benchmark, returns, industry_map)

    assert set(result.detail["industry"]) == {"金融", "消费"}
    assert round(result.total_excess_return, 6) == 0.02


def test_industry_brinson_attribution_handles_missing_benchmark() -> None:
    weights = pd.DataFrame({"AAA": [1.0]}, index=[pd.Timestamp("2024-01-02")])
    returns = pd.DataFrame({"AAA": [0.10]}, index=[pd.Timestamp("2024-01-02")])

    result = industry_brinson_attribution(weights, None, returns, {"AAA": "金融"})

    assert "missing_benchmark_weights" in result.warnings
    assert result.detail.iloc[0]["industry"] == "金融"
