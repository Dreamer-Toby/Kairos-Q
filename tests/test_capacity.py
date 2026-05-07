from __future__ import annotations

import pandas as pd

from src.analysis.capacity import estimate_strategy_capacity
from src.market.slippage import SqrtImpactSlippageModel


def _orders() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["AAA", "AAA"],
            "order_date": ["2024-01-02", "2024-01-03"],
            "executed_date": ["2024-01-02", "2024-01-03"],
            "size": [1000.0, -1200.0],
            "value": [10000.0, 13200.0],
        }
    )


def _market_data() -> dict[str, pd.DataFrame]:
    dates = pd.date_range("2024-01-02", periods=2)
    return {
        "AAA": pd.DataFrame(
            {
                "open": [10.0, 11.0],
                "high": [11.0, 12.0],
                "low": [9.0, 10.0],
                "close": [10.5, 11.5],
                "volume": [100000.0, 100000.0],
            },
            index=dates,
        )
    }


def test_capacity_estimation_builds_decay_curve() -> None:
    result = estimate_strategy_capacity(
        _orders(),
        _market_data(),
        SqrtImpactSlippageModel(impact_coefficient=1.0, fallback_bps=1.0),
        capital_grid=[10000.0, 100000.0],
        alpha_bps=10.0,
    )

    assert result.estimated_capacity is not None
    assert result.decay_curve["capital"].tolist() == [10000.0, 100000.0]


def test_capacity_estimation_handles_missing_orders() -> None:
    result = estimate_strategy_capacity(pd.DataFrame(), _market_data())

    assert result.estimated_capacity is None
    assert "missing_orders" in result.warnings


def test_capacity_estimation_handles_missing_market_data() -> None:
    result = estimate_strategy_capacity(_orders(), {})

    assert result.estimated_capacity is None
    assert "missing_market_data" in result.warnings
