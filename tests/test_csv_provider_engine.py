from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from src.data import CSVDataProvider
from src.engines import BacktestConfig, get_backtest_engine
from src.strategies import BuyAndHoldStrategy, MonthlyMomentumRotationStrategy


def _write_symbol_csv(data_dir: Path, symbol: str, start_price: float, daily_step: float) -> None:
    dates = pd.bdate_range("2024-01-01", periods=90)
    rows = []
    for index, current_date in enumerate(dates):
        close = start_price + index * daily_step
        rows.append(
            {
                "date": current_date.strftime("%Y-%m-%d"),
                "open": close - 0.1,
                "high": close + 0.2,
                "low": close - 0.2,
                "close": close,
                "volume": 1000 + index,
                "amount": close * (1000 + index),
            }
        )
    pd.DataFrame(rows).to_csv(data_dir / f"{symbol}.csv", index=False, encoding="utf-8-sig")


def test_csv_provider_with_buy_and_hold_runs_engine(tmp_path: Path) -> None:
    symbols = ["510300", "518880"]
    _write_symbol_csv(tmp_path, "510300", 10, 0.05)
    _write_symbol_csv(tmp_path, "518880", 20, 0.02)
    market_data = CSVDataProvider(tmp_path).get_history(symbols, date(2024, 1, 1), date(2024, 4, 30))
    strategy = BuyAndHoldStrategy()

    result = get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(
            symbols=symbols,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 4, 30),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params=strategy.spec.default_params,
        ),
    )

    assert result.strategy_id == "buy_and_hold"
    assert not result.equity_curve.empty
    assert not result.rebalances.empty


def test_csv_provider_with_monthly_momentum_runs_engine(tmp_path: Path) -> None:
    symbols = ["510300", "518880", "511010"]
    _write_symbol_csv(tmp_path, "510300", 10, 0.05)
    _write_symbol_csv(tmp_path, "518880", 20, 0.03)
    _write_symbol_csv(tmp_path, "511010", 30, 0.01)
    market_data = CSVDataProvider(tmp_path).get_history(symbols, date(2024, 1, 1), date(2024, 4, 30))
    strategy = MonthlyMomentumRotationStrategy()

    result = get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(
            symbols=symbols,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 4, 30),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={"lookback": 20, "top_n": 2},
        ),
    )

    assert result.strategy_id == "monthly_momentum_rotation"
    assert not result.equity_curve.empty
    assert not result.rebalances.empty

