from __future__ import annotations

import pytest

from src.experiments.parameter_grid import apply_parameter_set, expand_parameter_grid, parse_parameter_grid, parameter_grid_preview, validate_parameter_grid


def test_parameter_grid_parse_and_preview() -> None:
    grid = parse_parameter_grid(
        """
        {
          "strategy_params.lookback": [20, 60],
          "market_rule.slippage_bps": [0, 5]
        }
        """
    )

    assert grid["strategy_params.lookback"] == [20, 60]
    assert parameter_grid_preview(grid)["total_runs"] == 4


def test_parameter_grid_validation_and_errors() -> None:
    with pytest.raises(ValueError, match="JSON 格式错误"):
        parse_parameter_grid("{bad-json")

    validation = validate_parameter_grid({"lookback": []})
    assert validation.valid is False
    assert "不能为空" in validation.errors[0]

    with pytest.raises(ValueError, match="必须是 list"):
        parse_parameter_grid('{"lookback": 20}')


def test_parameter_grid_expand_is_stable_and_apply_does_not_mutate_base() -> None:
    base = {"strategy_params": {"lookback": 60, "top_n": 2}, "market_rule": {"slippage_bps": 0}}
    parameter_set = {"strategy_params.lookback": 120, "market_rule.slippage_bps": 5}
    applied = apply_parameter_set(base, parameter_set)

    assert applied["strategy_params"]["lookback"] == 120
    assert applied["market_rule"]["slippage_bps"] == 5
    assert base["strategy_params"]["lookback"] == 60
    assert base["market_rule"]["slippage_bps"] == 0

    expanded = expand_parameter_grid({"a": [1, 2], "b": ["x", "y"]})
    assert expanded == [{"a": 1, "b": "x"}, {"a": 1, "b": "y"}, {"a": 2, "b": "x"}, {"a": 2, "b": "y"}]
