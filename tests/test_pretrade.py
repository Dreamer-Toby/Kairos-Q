from __future__ import annotations

import pandas as pd

from src.oms import Order, PreTradeChecker, PreTradeConfig, PreTradeContext, PreTradeRule


def _context() -> PreTradeContext:
    dates = pd.date_range("2024-01-01", periods=5, freq="D")
    frame = pd.DataFrame({"close": [10, 10, 10, 10, 10], "volume": [1_000] * 5, "amount": [10_000] * 5}, index=dates)
    return PreTradeContext(
        portfolio_value=100_000,
        current_positions={"510300": 100},
        current_weights={"510300": 0.10},
        market_data={"510300": frame, "600000": frame},
        prices={"510300": 10.0, "600000": 10.0},
    )


def test_pretrade_rejects_st_buy() -> None:
    checker = PreTradeChecker(PreTradeConfig(enable_concentration=False, enable_liquidity=False, enable_max_order_value=False))

    result = checker.check(Order(symbol="ST600000", direction="BUY", quantity=100, price=10.0), _context())

    assert not result.passed
    assert "st_buy_blocked" in result.failed_rules


def test_pretrade_concentration_limit_rejects_large_order() -> None:
    checker = PreTradeChecker(PreTradeConfig(max_position_weight=0.30, enable_liquidity=False, enable_max_order_value=False))

    result = checker.check(Order(symbol="510300", direction="BUY", quantity=3_000, price=10.0), _context())

    assert not result.passed
    assert "concentration_limit" in result.failed_rules


def test_pretrade_liquidity_limit_uses_average_daily_value() -> None:
    checker = PreTradeChecker(PreTradeConfig(enable_concentration=False, max_order_to_adv=0.10, enable_max_order_value=False))

    result = checker.check(Order(symbol="510300", direction="BUY", quantity=200, price=10.0), _context())

    assert not result.passed
    assert "liquidity_limit" in result.failed_rules


def test_pretrade_max_order_value_rejects_large_notional() -> None:
    checker = PreTradeChecker(PreTradeConfig(enable_concentration=False, enable_liquidity=False, max_order_value=1_000))

    result = checker.check(Order(symbol="510300", direction="BUY", quantity=200, price=10.0), _context())

    assert not result.passed
    assert "max_order_value" in result.failed_rules


def test_pretrade_max_positions_rejects_new_position() -> None:
    checker = PreTradeChecker(
        PreTradeConfig(enable_concentration=False, enable_liquidity=False, enable_max_order_value=False, max_positions=1)
    )

    result = checker.check(Order(symbol="600000", direction="BUY", quantity=100, price=10.0), _context())

    assert not result.passed
    assert "max_positions" in result.failed_rules


def test_pretrade_frozen_symbol_rejects_order() -> None:
    checker = PreTradeChecker(PreTradeConfig(enable_concentration=False, enable_liquidity=False, enable_max_order_value=False, frozen_symbols=["510300"]))

    result = checker.check(Order(symbol="510300", direction="SELL", quantity=100, price=10.0), _context())

    assert not result.passed
    assert "frozen_symbol" in result.failed_rules


def test_pretrade_custom_rule_extension() -> None:
    class RejectAllRule(PreTradeRule):
        rule_id = "reject_all"

        def check(self, order, context):
            return False, "blocked by test"

    checker = PreTradeChecker(
        PreTradeConfig(enable_concentration=False, enable_liquidity=False, enable_max_order_value=False),
        custom_rules=[RejectAllRule()],
    )

    result = checker.check(Order(symbol="510300", direction="BUY", quantity=100, price=10.0), _context())

    assert not result.passed
    assert result.failed_rules == ["reject_all"]


def test_pretrade_pipeline_passes_safe_order() -> None:
    checker = PreTradeChecker(
        PreTradeConfig(enable_st_check=True, enable_concentration=True, max_position_weight=0.5, enable_liquidity=False, max_order_value=10_000)
    )

    result = checker.check(Order(symbol="510300", direction="BUY", quantity=100, price=10.0), _context())

    assert result.passed
