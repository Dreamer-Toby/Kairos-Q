from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src.analysis import analyze_performance, calculate_trade_stats
from src.engines import BacktestConfig, get_backtest_engine
from src.market import CashPolicy, MarketRule
from src.strategies.buy_and_hold import BuyAndHoldStrategy
from tests.conftest import make_mock_ohlcv


def test_order_records_include_fee_breakdown_fields() -> None:
    market_data = {"510300": make_mock_ohlcv(periods=5)}

    result = get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=BuyAndHoldStrategy(),
        config=BacktestConfig(
            symbols=["510300"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 10),
            initial_cash=100_000.0,
            commission=0.0003,
            strategy_params={},
            market_rule=MarketRule(
                enable_market_constraints=True,
                enable_volume_limit=False,
                fee_model="standard_cn",
                min_commission=5.0,
                etf_min_commission=0.0,
                stamp_tax_rate=0.0005,
                transfer_fee_rate=0.00001,
            ),
            cash_policy=CashPolicy(cash_buffer_pct=0.0),
        ),
    )

    assert {"stamp_tax", "transfer_fee", "total_fee", "expected_total_fee"}.issubset(result.orders.columns)


def test_performance_summary_can_include_fee_breakdown_from_orders() -> None:
    orders = pd.DataFrame(
        {
            "size": [100, -100],
            "commission": [1.0, 1.0],
            "stamp_tax": [0.0, 5.0],
            "transfer_fee": [0.1, 0.1],
            "total_fee": [1.1, 6.1],
        }
    )
    report = analyze_performance(pd.Series([100.0, 110.0], index=pd.date_range("2024-01-01", periods=2)), 100.0)

    report.metrics.update(calculate_trade_stats(orders, pd.DataFrame()))

    assert report.metrics["total_commission"] == 2.0
    assert report.metrics["total_stamp_tax"] == 5.0
    assert report.metrics["total_transfer_fee"] == 0.2
    assert report.metrics["total_fee"] == pytest.approx(7.2)
