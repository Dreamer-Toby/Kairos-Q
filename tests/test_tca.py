from __future__ import annotations

import pandas as pd

from src.analysis import TCAAnalyzer, analyze_tca


def test_tca_empty_orders_returns_safe_defaults() -> None:
    result = analyze_tca(pd.DataFrame())

    assert result.summary["order_count"] == 0
    assert result.summary["total_cost"] == 0.0


def test_tca_buy_implementation_shortfall() -> None:
    orders = pd.DataFrame([{"symbol": "AAA", "side": "buy", "arrival_price": 10.0, "filled_price": 10.1, "filled_quantity": 100, "commission": 1.0}])

    result = TCAAnalyzer().analyze(orders)

    assert round(result.order_costs.iloc[0]["implementation_shortfall"], 6) == 11.0
    assert round(result.summary["total_cost"], 6) == 11.0


def test_tca_sell_implementation_shortfall() -> None:
    orders = pd.DataFrame([{"symbol": "AAA", "side": "sell", "arrival_price": 10.0, "filled_price": 9.9, "filled_quantity": 100, "commission": 1.0}])

    result = analyze_tca(orders)

    assert round(result.order_costs.iloc[0]["implementation_shortfall"], 6) == 11.0


def test_tca_cost_breakdown_includes_fee_components() -> None:
    orders = pd.DataFrame(
        [
            {
                "symbol": "AAA",
                "side": "buy",
                "arrival_price": 10.0,
                "filled_price": 10.0,
                "filled_quantity": 100,
                "commission": 1.0,
                "stamp_tax": 2.0,
                "transfer_fee": 3.0,
                "total_fee": 6.0,
            }
        ]
    )

    result = analyze_tca(orders)

    assert result.summary["total_commission"] == 1.0
    assert result.order_costs.iloc[0]["total_cost"] == 6.0


def test_tca_execution_quality_score_is_bounded() -> None:
    orders = pd.DataFrame([{"symbol": "AAA", "side": "buy", "arrival_price": 10.0, "filled_price": 20.0, "filled_quantity": 100}])

    result = analyze_tca(orders)

    score = result.order_costs.iloc[0]["execution_quality_score"]
    assert 0.0 <= score <= 100.0


def test_tca_grouped_by_symbol_and_direction() -> None:
    orders = pd.DataFrame(
        [
            {"symbol": "AAA", "side": "buy", "arrival_price": 10.0, "filled_price": 10.1, "filled_quantity": 100},
            {"symbol": "BBB", "side": "sell", "arrival_price": 20.0, "filled_price": 20.1, "filled_quantity": 50},
        ]
    )

    result = analyze_tca(orders)

    assert set(result.by_symbol["symbol"]) == {"AAA", "BBB"}
    assert set(result.by_direction["direction"]) == {"buy", "sell"}
