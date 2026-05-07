from __future__ import annotations

from typing import Any

import pandas as pd


TRADE_STATS_DEFAULTS: dict[str, Any] = {
    "total_trade_count": 0,
    "buy_order_count": 0,
    "sell_order_count": 0,
    "closed_trade_count": 0,
    "successful_trade_count": 0,
    "failed_trade_count": 0,
    "trade_win_rate": 0.0,
    "average_win": None,
    "average_loss": None,
    "payoff_ratio": None,
    "max_single_win": None,
    "max_single_loss": None,
    "average_holding_days": None,
    "total_commission": 0.0,
    "total_stamp_tax": 0.0,
    "total_transfer_fee": 0.0,
    "total_fee": 0.0,
    "profit_factor": None,
}


def calculate_trade_stats(orders: pd.DataFrame | None = None, trades: pd.DataFrame | None = None) -> dict[str, Any]:
    """Calculate order and closed-trade statistics without changing backtest results."""
    orders = orders if isinstance(orders, pd.DataFrame) else pd.DataFrame()
    trades = trades if isinstance(trades, pd.DataFrame) else pd.DataFrame()
    stats = dict(TRADE_STATS_DEFAULTS)

    sizes = _numeric_series(orders, "size")
    if not sizes.empty:
        stats["buy_order_count"] = int((sizes > 0).sum())
        stats["sell_order_count"] = int((sizes < 0).sum())
    else:
        stats["buy_order_count"] = _side_count(orders, {"buy", "long"})
        stats["sell_order_count"] = _side_count(orders, {"sell", "short"})
    stats["total_trade_count"] = int(len(orders))
    stats["total_commission"] = float(_numeric_series(orders, "commission").fillna(0.0).sum())
    stats["total_stamp_tax"] = float(_numeric_series(orders, "stamp_tax").fillna(0.0).sum())
    stats["total_transfer_fee"] = float(_numeric_series(orders, "transfer_fee").fillna(0.0).sum())
    total_fee = _numeric_series(orders, "total_fee")
    stats["total_fee"] = float(total_fee.fillna(0.0).sum()) if not total_fee.empty else float(
        stats["total_commission"] + stats["total_stamp_tax"] + stats["total_transfer_fee"]
    )

    pnl = _pnl_series(trades)
    if pnl.empty:
        return stats

    wins = pnl[pnl > 0]
    losses = pnl[pnl < 0]
    stats["closed_trade_count"] = int(len(pnl))
    stats["successful_trade_count"] = int(len(wins))
    stats["failed_trade_count"] = int(len(losses))
    stats["trade_win_rate"] = float(len(wins) / len(pnl)) if len(pnl) else 0.0
    stats["average_win"] = float(wins.mean()) if not wins.empty else None
    stats["average_loss"] = float(losses.mean()) if not losses.empty else None
    stats["payoff_ratio"] = _safe_ratio(stats["average_win"], abs(stats["average_loss"])) if stats["average_loss"] is not None else None
    stats["max_single_win"] = float(wins.max()) if not wins.empty else None
    stats["max_single_loss"] = float(losses.min()) if not losses.empty else None
    stats["average_holding_days"] = _average_holding_days(trades)
    total_profit = float(wins.sum()) if not wins.empty else 0.0
    total_loss = float(abs(losses.sum())) if not losses.empty else 0.0
    stats["profit_factor"] = _safe_ratio(total_profit, total_loss) if total_loss else (None if total_profit > 0 else 0.0)
    return stats


def _numeric_series(frame: pd.DataFrame, column: str) -> pd.Series:
    if frame.empty or column not in frame.columns:
        return pd.Series(dtype=float)
    return pd.to_numeric(frame[column], errors="coerce").dropna()


def _pnl_series(trades: pd.DataFrame) -> pd.Series:
    if trades.empty:
        return pd.Series(dtype=float)
    for column in ("pnlcomm", "pnl_comm", "pnl"):
        if column in trades.columns:
            return pd.to_numeric(trades[column], errors="coerce").dropna()
    return pd.Series(dtype=float)


def _side_count(orders: pd.DataFrame, values: set[str]) -> int:
    for column in ("side", "action", "order_side"):
        if column in orders.columns:
            sides = orders[column].fillna("").astype(str).str.lower()
            return int(sides.isin(values).sum())
    return 0


def _average_holding_days(trades: pd.DataFrame) -> float | None:
    if trades.empty or "open_date" not in trades.columns or "close_date" not in trades.columns:
        return None
    open_dates = pd.to_datetime(trades["open_date"], errors="coerce")
    close_dates = pd.to_datetime(trades["close_date"], errors="coerce")
    durations = (close_dates - open_dates).dt.days.dropna()
    if durations.empty:
        return None
    return float(durations.mean())


def _safe_ratio(numerator: Any, denominator: Any) -> float | None:
    if numerator is None or denominator is None:
        return None
    numerator_value = pd.to_numeric(pd.Series([numerator]), errors="coerce").iloc[0]
    denominator_value = pd.to_numeric(pd.Series([denominator]), errors="coerce").iloc[0]
    if pd.isna(numerator_value) or pd.isna(denominator_value) or float(denominator_value) == 0.0:
        return None
    return float(numerator_value) / float(denominator_value)
