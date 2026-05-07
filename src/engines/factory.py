from __future__ import annotations

from src.engines.backtrader_engine import BacktraderEngine
from src.engines.base import BacktestEngine


def get_backtest_engine(engine_id: str = "backtrader") -> BacktestEngine:
    """Return a backtest engine by id."""
    if engine_id == "backtrader":
        return BacktraderEngine()
    raise ValueError(f"未知回测引擎: {engine_id}")

