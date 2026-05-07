from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


@dataclass
class TCAResult:
    order_costs: pd.DataFrame
    summary: dict[str, Any]
    by_symbol: pd.DataFrame
    by_direction: pd.DataFrame

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_costs": self.order_costs.to_dict(orient="records"),
            "summary": dict(self.summary),
            "by_symbol": self.by_symbol.to_dict(orient="records"),
            "by_direction": self.by_direction.to_dict(orient="records"),
        }


class TCAAnalyzer:
    """Transaction cost analysis for OMS / Paper Trading order records."""

    def analyze(self, orders: pd.DataFrame | list[dict[str, Any]]) -> TCAResult:
        frame = pd.DataFrame(orders).copy()
        if frame.empty:
            return TCAResult(
                order_costs=pd.DataFrame(),
                summary={"order_count": 0, "average_implementation_shortfall_bps": 0.0, "total_cost": 0.0, "average_execution_quality_score": 0.0},
                by_symbol=pd.DataFrame(),
                by_direction=pd.DataFrame(),
            )
        frame["direction"] = _series(frame, "direction", _series(frame, "side", "")).fillna("").astype(str).str.lower()
        arrival = _numeric(_series(frame, "arrival_price", _series(frame, "price", 0.0)))
        filled = _numeric(_series(frame, "filled_price", _series(frame, "price", 0.0)))
        quantity = _numeric(_series(frame, "filled_quantity", _series(frame, "quantity", _series(frame, "adjusted_size", 0.0)))).abs()
        signed = _numeric(_series(frame, "adjusted_size", quantity))
        has_direction = frame["direction"].isin(["buy", "sell"])
        is_buy = frame["direction"].eq("buy").where(has_direction, signed > 0)
        side_sign = is_buy.map(lambda value: 1.0 if value else -1.0)
        notional = quantity * filled
        commission = _numeric(_series(frame, "commission", 0.0))
        stamp_tax = _numeric(_series(frame, "stamp_tax", 0.0))
        transfer_fee = _numeric(_series(frame, "transfer_fee", 0.0))
        explicit_total = _numeric(_series(frame, "total_fee", commission + stamp_tax + transfer_fee))
        slippage_cost = (filled - arrival) * quantity * side_sign
        implementation_shortfall = slippage_cost + explicit_total
        implementation_shortfall_bps = implementation_shortfall / notional.replace(0.0, pd.NA) * 10_000
        quality_score = (100.0 - implementation_shortfall_bps.fillna(0.0).clip(lower=0.0)).clip(lower=0.0, upper=100.0)
        costs = frame.copy()
        costs["arrival_price"] = arrival
        costs["execution_price"] = filled
        costs["quantity"] = quantity
        costs["notional"] = notional
        costs["slippage_cost"] = slippage_cost
        costs["commission_cost"] = commission
        costs["stamp_tax_cost"] = stamp_tax
        costs["transfer_fee_cost"] = transfer_fee
        costs["total_cost"] = implementation_shortfall
        costs["implementation_shortfall"] = implementation_shortfall
        costs["implementation_shortfall_bps"] = implementation_shortfall_bps.fillna(0.0)
        costs["execution_quality_score"] = quality_score
        summary = {
            "order_count": int(len(costs)),
            "average_implementation_shortfall_bps": float(costs["implementation_shortfall_bps"].mean()),
            "total_cost": float(costs["total_cost"].sum()),
            "total_commission": float(costs["commission_cost"].sum()),
            "total_slippage_cost": float(costs["slippage_cost"].sum()),
            "average_execution_quality_score": float(costs["execution_quality_score"].mean()),
        }
        by_symbol = _group_costs(costs, "symbol")
        by_direction = _group_costs(costs, "direction")
        return TCAResult(order_costs=costs, summary=summary, by_symbol=by_symbol, by_direction=by_direction)


def _numeric(value: Any) -> pd.Series:
    if isinstance(value, pd.Series):
        return pd.to_numeric(value, errors="coerce").fillna(0.0).astype(float)
    return pd.to_numeric(pd.Series(value), errors="coerce").fillna(0.0).astype(float)


def _series(frame: pd.DataFrame, column: str, default: Any) -> pd.Series:
    if column in frame.columns:
        return frame[column]
    if isinstance(default, pd.Series):
        return default.reindex(frame.index).fillna(0.0 if default.dtype.kind in {"i", "u", "f"} else "")
    return pd.Series([default] * len(frame), index=frame.index)


def _group_costs(frame: pd.DataFrame, column: str) -> pd.DataFrame:
    if column not in frame.columns or frame.empty:
        return pd.DataFrame()
    grouped = frame.groupby(column, dropna=False).agg(
        order_count=("symbol", "count"),
        total_notional=("notional", "sum"),
        total_cost=("total_cost", "sum"),
        average_implementation_shortfall_bps=("implementation_shortfall_bps", "mean"),
        average_execution_quality_score=("execution_quality_score", "mean"),
    )
    return grouped.reset_index()


def analyze_tca(orders: pd.DataFrame | list[dict[str, Any]]) -> TCAResult:
    return TCAAnalyzer().analyze(orders)
