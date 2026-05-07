from __future__ import annotations

import pandas as pd

from src.market.rules import BarState
from src.market.slippage import FixedBpsSlippageModel, SqrtImpactSlippageModel


def _bar(volume: float = 10000.0) -> BarState:
    return BarState(
        date=pd.Timestamp("2024-01-02"),
        symbol="510300",
        open=10.0,
        high=11.0,
        low=9.0,
        close=10.0,
        volume=volume,
        limit_up=11.0,
        limit_down=9.0,
    )


def test_sqrt_impact_slippage_basic_calculation() -> None:
    model = SqrtImpactSlippageModel(impact_coefficient=1.0, max_bps=1000.0)

    bps = model.estimate_bps(order_size=1000.0, bar=_bar(10000.0), volatility=0.02)

    assert round(bps, 4) == round(0.02 * (0.1**0.5) * 10000, 4)


def test_sqrt_impact_slippage_handles_zero_volume() -> None:
    model = SqrtImpactSlippageModel(fallback_bps=3.0)

    assert model.estimate_bps(order_size=1000.0, bar=_bar(0.0), volatility=0.02) == 3.0


def test_sqrt_impact_and_fixed_bps_apply_different_prices() -> None:
    bar = _bar(10000.0)
    fixed_price, _ = FixedBpsSlippageModel(5.0).apply(bar=bar, is_buy=True)
    impact_price, _ = SqrtImpactSlippageModel(impact_coefficient=1.0, max_bps=1000.0).apply(
        bar=bar,
        is_buy=True,
        order_size=1000.0,
        volatility=0.02,
    )

    assert fixed_price != impact_price
    assert impact_price > bar.open
