from __future__ import annotations

import math

import pandas as pd

from src.factors.neutralization import double_neutralize, industry_neutralize, market_cap_neutralize


def test_industry_neutralize_removes_group_mean() -> None:
    values = pd.Series({"AAA": 1.0, "BBB": 3.0, "CCC": 10.0})
    industry_map = {"AAA": "金融", "BBB": "金融", "CCC": "消费"}

    result = industry_neutralize(values, industry_map)

    assert result.loc["AAA"] == -1.0
    assert result.loc["BBB"] == 1.0
    assert result.loc["CCC"] == 0.0


def test_market_cap_neutralize_removes_log_cap_relation() -> None:
    caps = pd.Series({"AAA": 100.0, "BBB": 400.0, "CCC": 1600.0, "DDD": 6400.0})
    values = pd.Series({symbol: 2.0 + 3.0 * math.log(value) for symbol, value in caps.items()})

    result = market_cap_neutralize(values, caps)

    assert result.abs().max() < 1e-10


def test_market_cap_neutralize_handles_insufficient_valid_caps() -> None:
    values = pd.Series({"AAA": 1.0, "BBB": 3.0})
    caps = pd.Series({"AAA": 0.0, "BBB": None})

    result = market_cap_neutralize(values, caps)

    assert result.round(6).tolist() == [-1.0, 1.0]


def test_double_neutralize_removes_industry_and_cap_effects() -> None:
    values = pd.Series({"AAA": 1.0, "BBB": 2.0, "CCC": 5.0, "DDD": 6.0})
    caps = pd.Series({"AAA": 100.0, "BBB": 200.0, "CCC": 100.0, "DDD": 200.0})
    industry_map = {"AAA": "金融", "BBB": "金融", "CCC": "消费", "DDD": "消费"}

    result = double_neutralize(values, industry_map, caps)

    assert result.abs().max() < 1e-10
