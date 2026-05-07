from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from typing import Any, Mapping, Sequence

import pandas as pd

from src.market.rules import CashPolicy, MarketRule
from src.risk.rules import PortfolioConstraintConfig
from src.strategies.base import StrategyBase


@dataclass(frozen=True)
class BacktestConfig:
    symbols: Sequence[str]
    start_date: date
    end_date: date
    initial_cash: float
    commission: float
    strategy_params: Mapping[str, Any]
    market_rule: MarketRule | None = None
    cash_policy: CashPolicy | None = None
    portfolio_constraints: PortfolioConstraintConfig | None = None
    universe_provider: Any | None = None


@dataclass
class BacktestResult:
    equity_curve: pd.DataFrame
    rebalances: pd.DataFrame
    orders: pd.DataFrame
    trades: pd.DataFrame
    positions: pd.DataFrame
    position_history: pd.DataFrame
    rebalance_plans: pd.DataFrame
    cash_records: pd.DataFrame
    final_value: float
    initial_cash: float
    engine_name: str
    strategy_id: str


class BacktestEngine(ABC):
    """Backtest engine interface for Backtrader, RQAlpha or future engines."""

    @abstractmethod
    def run(
        self,
        market_data: Mapping[str, pd.DataFrame],
        strategy: StrategyBase,
        config: BacktestConfig,
    ) -> BacktestResult:
        """Run backtest and return structured result."""
