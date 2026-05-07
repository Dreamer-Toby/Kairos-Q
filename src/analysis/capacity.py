from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from src.market.slippage import FixedBpsSlippageModel


@dataclass(frozen=True)
class CapacityResult:
    estimated_capacity: float | None
    decay_curve: pd.DataFrame
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "estimated_capacity": self.estimated_capacity,
            "warnings": self.warnings,
            "rows": int(len(self.decay_curve)),
        }


def estimate_strategy_capacity(
    orders: pd.DataFrame,
    market_data: dict[str, pd.DataFrame],
    impact_model: Any | None = None,
    *,
    capital_grid: list[float] | None = None,
    alpha_bps: float = 50.0,
) -> CapacityResult:
    if orders is None or orders.empty:
        return CapacityResult(None, pd.DataFrame(), ["missing_orders"])
    if not market_data:
        return CapacityResult(None, pd.DataFrame(), ["missing_market_data"])
    model = impact_model or FixedBpsSlippageModel(0.0)
    grid = capital_grid or [1_000_000, 5_000_000, 10_000_000, 20_000_000, 50_000_000, 100_000_000]
    base_value = _base_traded_value(orders)
    records: list[dict[str, Any]] = []
    for capital in grid:
        scale = float(capital) / base_value if base_value > 0 else 1.0
        impacts: list[float] = []
        for row in orders.itertuples(index=False):
            symbol = str(getattr(row, "symbol", ""))
            size = abs(float(getattr(row, "size", 0.0) or getattr(row, "expected_size", 0.0) or 0.0)) * scale
            bar = _bar_for_order(symbol, getattr(row, "executed_date", None) or getattr(row, "order_date", None), market_data)
            if bar is None:
                continue
            try:
                impacts.append(float(model.estimate_bps(order_size=size, bar=bar, volatility=None)))
            except TypeError:
                impacts.append(float(getattr(model, "slippage_bps", 0.0)))
        avg_impact = float(np.mean(impacts)) if impacts else 0.0
        records.append(
            {
                "capital": float(capital),
                "avg_impact_bps": avg_impact,
                "alpha_bps": float(alpha_bps),
                "net_alpha_bps": float(alpha_bps) - avg_impact,
            }
        )
    curve = pd.DataFrame(records)
    exhausted = curve[curve["net_alpha_bps"] <= 0]
    capacity = float(exhausted.iloc[0]["capital"]) if not exhausted.empty else float(curve.iloc[-1]["capital"])
    return CapacityResult(capacity, curve, [])


def _base_traded_value(orders: pd.DataFrame) -> float:
    if "value" in orders.columns:
        value = pd.to_numeric(orders["value"], errors="coerce").abs().sum()
        if value > 0:
            return float(value)
    return 1_000_000.0


def _bar_for_order(symbol: str, date_value: object, market_data: dict[str, pd.DataFrame]) -> Any | None:
    frame = market_data.get(symbol)
    if frame is None or frame.empty or date_value is None:
        return None
    date = pd.Timestamp(date_value)
    if date not in frame.index:
        candidates = frame.loc[frame.index >= date]
        if candidates.empty:
            return None
        row = candidates.iloc[0]
    else:
        row = frame.loc[date]
    from src.market.rules import BarState

    return BarState(
        symbol=symbol,
        date=date,
        open=float(row.get("open", row.get("close", 0.0))),
        high=float(row.get("high", row.get("close", 0.0))),
        low=float(row.get("low", row.get("close", 0.0))),
        close=float(row.get("close", 0.0)),
        volume=float(row.get("volume", 0.0)),
    )
