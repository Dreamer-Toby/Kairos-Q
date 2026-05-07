from __future__ import annotations

import pandas as pd

from src.analysis.trade_stats import calculate_trade_stats


def _orders() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "symbol": ["AAA", "AAA", "BBB"],
            "size": [100, -100, 50],
            "commission": [1.0, 1.5, 0.5],
        }
    )


def test_trade_stats_calculates_core_trade_metrics() -> None:
    trades = pd.DataFrame({"pnl_comm": [10.0, -5.0, 20.0]})

    stats = calculate_trade_stats(_orders(), trades)

    assert stats["total_trade_count"] == 3
    assert stats["buy_order_count"] == 2
    assert stats["sell_order_count"] == 1
    assert stats["closed_trade_count"] == 3
    assert stats["successful_trade_count"] == 2
    assert stats["failed_trade_count"] == 1
    assert round(stats["trade_win_rate"], 4) == 0.6667
    assert stats["average_win"] == 15.0
    assert stats["average_loss"] == -5.0
    assert stats["payoff_ratio"] == 3.0
    assert stats["max_single_win"] == 20.0
    assert stats["max_single_loss"] == -5.0
    assert stats["total_commission"] == 3.0
    assert stats["profit_factor"] == 6.0


def test_trade_stats_handles_empty_inputs() -> None:
    stats = calculate_trade_stats(pd.DataFrame(), pd.DataFrame())

    assert stats["total_trade_count"] == 0
    assert stats["closed_trade_count"] == 0
    assert stats["trade_win_rate"] == 0.0
    assert stats["profit_factor"] is None


def test_trade_stats_handles_missing_columns() -> None:
    stats = calculate_trade_stats(pd.DataFrame({"symbol": ["AAA"]}), pd.DataFrame({"symbol": ["AAA"]}))

    assert stats["total_trade_count"] == 1
    assert stats["buy_order_count"] == 0
    assert stats["closed_trade_count"] == 0


def test_trade_stats_all_winning_trades() -> None:
    stats = calculate_trade_stats(_orders(), pd.DataFrame({"pnl": [5.0, 10.0]}))

    assert stats["successful_trade_count"] == 2
    assert stats["failed_trade_count"] == 0
    assert stats["trade_win_rate"] == 1.0
    assert stats["profit_factor"] is None
    assert stats["payoff_ratio"] is None


def test_trade_stats_all_losing_trades() -> None:
    stats = calculate_trade_stats(_orders(), pd.DataFrame({"pnlcomm": [-5.0, -10.0]}))

    assert stats["successful_trade_count"] == 0
    assert stats["failed_trade_count"] == 2
    assert stats["trade_win_rate"] == 0.0
    assert stats["average_win"] is None
    assert stats["average_loss"] == -7.5
    assert stats["profit_factor"] == 0.0


def test_trade_stats_no_closed_trades_keeps_order_counts() -> None:
    stats = calculate_trade_stats(_orders(), pd.DataFrame())

    assert stats["total_trade_count"] == 3
    assert stats["closed_trade_count"] == 0
    assert stats["total_commission"] == 3.0


def test_trade_stats_average_holding_days_when_dates_exist() -> None:
    trades = pd.DataFrame(
        {
            "open_date": ["2024-01-01", "2024-01-10"],
            "close_date": ["2024-01-06", "2024-01-20"],
            "pnl": [5.0, -2.0],
        }
    )

    stats = calculate_trade_stats(_orders(), trades)

    assert stats["average_holding_days"] == 7.5


def test_trade_stats_counts_order_side_when_size_missing() -> None:
    orders = pd.DataFrame({"side": ["buy", "sell", "hold"], "commission": [1.0, 1.0, 1.0]})

    stats = calculate_trade_stats(orders, pd.DataFrame({"pnl": [1.0]}))

    assert stats["buy_order_count"] == 1
    assert stats["sell_order_count"] == 1
