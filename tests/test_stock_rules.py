from __future__ import annotations

from datetime import date

import pandas as pd

from src.data.universe import UniverseProvider
from src.engines import BacktestConfig
from src.engines.backtrader_engine import BacktraderEngine
from src.market import BarState, CommissionModel, FixedBpsSlippageModel, MarketRule, TradeConstraintChecker, resolve_market_rule_for_symbol
from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class EqualTargetStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="equal_target_test",
        name="Equal Target Test",
        description="test",
        default_params={},
        param_schema={},
        required_data_fields=["close"],
        supported_frequencies=["daily"],
        asset_types=["etf", "stock"],
    )

    def generate_target_weights(self, market_data, current_date, symbols, params, state):
        weight = 1.0 / len(symbols)
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights={symbol: weight for symbol in symbols},
            signals=[Signal(symbol=symbol, score=1.0, selected=True, target_weight=weight) for symbol in symbols],
            reason="test_equal",
        )


def _ohlcv(close: list[float], *, is_st: bool = False) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=len(close), freq="D")
    return pd.DataFrame(
        {
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": [100_000] * len(close),
            "is_st": [is_st] * len(close),
        },
        index=index,
    )


def test_main_board_stock_uses_ten_percent_price_limit() -> None:
    frame = _ohlcv([10.0, 10.0])

    bar = BarState.from_frame(symbol="600000", frame=frame, execution_date=pd.Timestamp("2024-01-02"), rule=MarketRule())

    assert bar.limit_up == 11.0
    assert bar.limit_down == 9.0
    assert bar.asset_type == "stock"


def test_chinext_stock_uses_twenty_percent_price_limit() -> None:
    frame = _ohlcv([10.0, 10.0])

    bar = BarState.from_frame(symbol="300750", frame=frame, execution_date=pd.Timestamp("2024-01-02"), rule=MarketRule())

    assert bar.limit_up == 12.0
    assert bar.limit_down == 8.0


def test_st_stock_uses_five_percent_price_limit() -> None:
    frame = _ohlcv([10.0, 10.0], is_st=True)

    bar = BarState.from_frame(symbol="600000", frame=frame, execution_date=pd.Timestamp("2024-01-02"), rule=MarketRule())

    assert bar.limit_up == 10.5
    assert bar.limit_down == 9.5
    assert bar.is_st is True


def test_market_rule_manual_override_can_force_etf_rules_for_stock_code() -> None:
    rule = resolve_market_rule_for_symbol(MarketRule(asset_type_override="etf"), "600000")

    assert rule.asset_type == "etf"
    assert rule.stamp_tax_rate == 0.0


def test_index_is_rejected_by_trade_constraint_checker() -> None:
    checker = TradeConstraintChecker(
        rule=MarketRule(enable_market_constraints=True),
        commission_model=CommissionModel(0.0003),
        slippage_model=FixedBpsSlippageModel(),
    )
    bar = BarState(date=pd.Timestamp("2024-01-02"), symbol="000300", open=100, high=100, low=100, close=100, volume=100_000, asset_type="index")

    decision = checker.evaluate(requested_size=100, bar=bar, cash=100_000, current_position_size=0)

    assert decision.status == "rejected"
    assert decision.reject_reason == "asset_not_tradable"


def test_universe_filters_asset_type() -> None:
    provider = UniverseProvider(records=[{"symbol": "510300"}, {"symbol": "600000"}])

    assert provider.get_tradable_symbols("2024-01-02", asset_type="stock") == ["600000"]


def test_universe_excludes_st_by_default_and_can_include_it() -> None:
    records = [{"symbol": "600000", "is_st": True}, {"symbol": "510300"}]
    provider = UniverseProvider(records=records)
    include_provider = UniverseProvider(records=records, include_st=True)

    assert "600000" not in provider.get_tradable_symbols("2024-01-02")
    assert "600000" in include_provider.get_tradable_symbols("2024-01-02")


def test_mixed_asset_backtest_records_asset_type() -> None:
    market_data = {
        "510300": _ohlcv([10.0, 10.1, 10.2, 10.3]),
        "600000": _ohlcv([20.0, 20.1, 20.2, 20.3]),
    }
    config = BacktestConfig(
        symbols=["510300", "600000"],
        start_date=date(2024, 1, 1),
        end_date=date(2024, 1, 4),
        initial_cash=100_000,
        commission=0.0,
        strategy_params={},
        market_rule=MarketRule(asset_type_override="auto", enable_market_constraints=False),
    )

    result = BacktraderEngine().run(market_data, EqualTargetStrategy(), config)

    assert not result.orders.empty
    assert {"etf", "stock"}.issubset(set(result.orders["asset_type"].dropna()))
