from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Mapping

import pandas as pd

from src.market.asset_type import is_st_symbol
from src.oms.order import Order, OrderDirection


@dataclass
class PreTradeConfig:
    enable_st_check: bool = True
    enable_concentration: bool = True
    max_position_weight: float = 0.30
    enable_liquidity: bool = True
    liquidity_window: int = 20
    max_order_to_adv: float = 0.10
    enable_max_order_value: bool = True
    max_order_value: float = 1_000_000.0
    max_positions: int | None = None
    frozen_symbols: list[str] = field(default_factory=list)


@dataclass
class PreTradeContext:
    portfolio_value: float
    current_positions: dict[str, float] = field(default_factory=dict)
    current_weights: dict[str, float] = field(default_factory=dict)
    market_data: Mapping[str, pd.DataFrame] | None = None
    prices: Mapping[str, float] | None = None
    frozen_symbols: set[str] = field(default_factory=set)


@dataclass
class PreTradeResult:
    passed: bool
    failed_rules: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)


class PreTradeRule(ABC):
    rule_id = "custom_rule"

    @abstractmethod
    def check(self, order: Order, context: PreTradeContext) -> tuple[bool, str]:
        """Return (passed, detail)."""


class PreTradeChecker:
    """Composable pre-trade check pipeline for OMS orders."""

    def __init__(self, config: PreTradeConfig | None = None, *, custom_rules: list[PreTradeRule] | None = None) -> None:
        self.config = config or PreTradeConfig()
        self.custom_rules = custom_rules or []

    def check(self, order: Order, context: PreTradeContext | None = None) -> PreTradeResult:
        ctx = context or PreTradeContext(portfolio_value=0.0)
        failed_rules: list[str] = []
        details: list[str] = []

        self._check_frozen_symbol(order, ctx, failed_rules, details)
        self._check_st_buy(order, failed_rules, details)
        self._check_concentration(order, ctx, failed_rules, details)
        self._check_liquidity(order, ctx, failed_rules, details)
        self._check_max_order_value(order, failed_rules, details)
        self._check_max_positions(order, ctx, failed_rules, details)

        for rule in self.custom_rules:
            passed, detail = rule.check(order, ctx)
            if not passed:
                failed_rules.append(rule.rule_id)
                details.append(detail)

        return PreTradeResult(passed=not failed_rules, failed_rules=failed_rules, details=details)

    def _check_frozen_symbol(self, order: Order, context: PreTradeContext, failed: list[str], details: list[str]) -> None:
        frozen = {str(item) for item in self.config.frozen_symbols} | {str(item) for item in context.frozen_symbols}
        if order.symbol in frozen:
            failed.append("frozen_symbol")
            details.append(f"{order.symbol} 已冻结，禁止新订单")

    def _check_st_buy(self, order: Order, failed: list[str], details: list[str]) -> None:
        if not self.config.enable_st_check or order.direction != OrderDirection.BUY:
            return
        if is_st_symbol(order.symbol) or bool(order.metadata.get("is_st", False)):
            failed.append("st_buy_blocked")
            details.append(f"{order.symbol} 是 ST 标的，默认禁止买入")

    def _check_concentration(self, order: Order, context: PreTradeContext, failed: list[str], details: list[str]) -> None:
        if not self.config.enable_concentration or context.portfolio_value <= 0:
            return
        current_weight = float(context.current_weights.get(order.symbol, 0.0))
        signed_value = order.notional if order.direction == OrderDirection.BUY else -order.notional
        post_weight = max((current_weight * context.portfolio_value + signed_value) / context.portfolio_value, 0.0)
        if post_weight > self.config.max_position_weight + 1e-12:
            failed.append("concentration_limit")
            details.append(f"{order.symbol} 下单后权重 {post_weight:.2%} 超过上限 {self.config.max_position_weight:.2%}")

    def _check_liquidity(self, order: Order, context: PreTradeContext, failed: list[str], details: list[str]) -> None:
        if not self.config.enable_liquidity:
            return
        frame = None if context.market_data is None else context.market_data.get(order.symbol)
        adv = _average_daily_value(frame, window=self.config.liquidity_window)
        if adv is None or adv <= 0:
            return
        limit = adv * self.config.max_order_to_adv
        if order.notional > limit + 1e-12:
            failed.append("liquidity_limit")
            details.append(f"{order.symbol} 订单金额 {order.notional:.2f} 超过 ADV 限额 {limit:.2f}")

    def _check_max_order_value(self, order: Order, failed: list[str], details: list[str]) -> None:
        if not self.config.enable_max_order_value:
            return
        if order.notional > self.config.max_order_value + 1e-12:
            failed.append("max_order_value")
            details.append(f"订单金额 {order.notional:.2f} 超过单笔上限 {self.config.max_order_value:.2f}")

    def _check_max_positions(self, order: Order, context: PreTradeContext, failed: list[str], details: list[str]) -> None:
        if self.config.max_positions is None or order.direction != OrderDirection.BUY:
            return
        held = {symbol for symbol, qty in context.current_positions.items() if abs(float(qty)) > 1e-12}
        if order.symbol not in held and len(held) >= self.config.max_positions:
            failed.append("max_positions")
            details.append(f"持仓数量已达上限 {self.config.max_positions}")


def _average_daily_value(frame: pd.DataFrame | None, *, window: int) -> float | None:
    if frame is None or frame.empty:
        return None
    data = frame.tail(max(int(window), 1)).copy()
    if "amount" in data.columns:
        values = pd.to_numeric(data["amount"], errors="coerce")
    elif {"volume", "close"}.issubset(data.columns):
        values = pd.to_numeric(data["volume"], errors="coerce") * pd.to_numeric(data["close"], errors="coerce")
    else:
        return None
    values = values.dropna()
    if values.empty:
        return None
    return float(values.mean())
