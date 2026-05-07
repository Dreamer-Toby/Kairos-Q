from __future__ import annotations

import json

import pandas as pd
import pytest

from src.analysis.sensitivity import parameter_sensitivity_heatmap


def test_parameter_sensitivity_heatmap_pivots_two_parameters() -> None:
    frame = pd.DataFrame(
        {
            "parameter_set": [
                json.dumps({"lookback": 20, "top_n": 1}),
                json.dumps({"lookback": 20, "top_n": 2}),
                json.dumps({"lookback": 60, "top_n": 1}),
                json.dumps({"lookback": 60, "top_n": 2}),
            ],
            "run_score": [1.0, 2.0, 3.0, 4.0],
        }
    )

    heatmap = parameter_sensitivity_heatmap(frame, "lookback", "top_n", "run_score")

    assert heatmap.loc[1, 20] == 1.0
    assert heatmap.loc[2, 60] == 4.0


def test_parameter_sensitivity_heatmap_supports_dotted_parameter_names() -> None:
    frame = pd.DataFrame(
        {
            "parameter_set": [json.dumps({"strategy_params.lookback": 20, "strategy_params.top_n": 1})],
            "sharpe": [1.5],
        }
    )

    heatmap = parameter_sensitivity_heatmap(frame, "lookback", "top_n", "sharpe")

    assert heatmap.loc[1, 20] == 1.5


def test_parameter_sensitivity_heatmap_returns_empty_for_missing_columns() -> None:
    heatmap = parameter_sensitivity_heatmap(pd.DataFrame({"run_score": [1.0]}), "x", "y", "run_score")

    assert heatmap.empty


def test_parameter_sensitivity_heatmap_rejects_unknown_metric() -> None:
    with pytest.raises(ValueError):
        parameter_sensitivity_heatmap(pd.DataFrame(), "x", "y", "unknown")
