from __future__ import annotations

import math
from dataclasses import dataclass

from src.market.fees import CommissionModel, FeeSchedule, calculate_trade_fees
from src.market.rules import BarState, MarketRule, resolve_market_rule_for_symbol
from src.market.slippage import FixedBpsSlippageModel, SqrtImpactSlippageModel
from src.logging.logger import get_logger


logger = get_logger(__name__)


@dataclass(frozen=True)
class ExecutionDecision:
    status: str
    requested_size: float
    adjusted_size: float
    execution_price: float
    expected_value: float
    expected_commission: float
    expected_stamp_tax: float = 0.0
    expected_transfer_fee: float = 0.0
    expected_total_fee: float = 0.0
    reject_reason: str | None = None
    price_capped: bool = False
    slippage_bps: float = 0.0
    max_fill_shares: float | None = None

    @property
    def should_submit(self) -> bool:
        return self.status in {"filled", "partially_filled"} and self.adjusted_size != 0


class TradeConstraintChecker:
    def __init__(
        self,
        *,
        rule: MarketRule,
        commission_model: CommissionModel,
        slippage_model: FixedBpsSlippageModel | SqrtImpactSlippageModel,
    ) -> None:
        self.rule = rule
        self.commission_model = commission_model
        self.slippage_model = slippage_model
        self.fee_schedule = FeeSchedule(
            commission_rate=commission_model.commission_rate,
            min_commission=rule.min_commission,
            stamp_tax_rate=rule.stamp_tax_rate,
            transfer_fee_rate=rule.transfer_fee_rate,
            etf_min_commission=rule.etf_min_commission,
        )

    def evaluate(
        self,
        *,
        requested_size: float,
        bar: BarState,
        cash: float,
        current_position_size: float,
        volatility: float | None = None,
    ) -> ExecutionDecision:
        rule = resolve_market_rule_for_symbol(self.rule, bar.symbol, is_st=bar.is_st)
        is_buy = requested_size > 0
        if requested_size == 0:
            return self._reject(requested_size, bar.open, "zero_size", symbol=bar.symbol)

        if not rule.asset_type or str(rule.asset_type).lower() == "index":
            return self._reject(requested_size, bar.open, "asset_not_tradable", symbol=bar.symbol)

        if rule.enable_suspension_check and (bar.is_suspended or not bar.is_tradable or bar.volume <= 0):
            return self._reject(requested_size, bar.open, "suspended_or_not_tradable", symbol=bar.symbol)

        if rule.enable_limit_check:
            if is_buy and bar.limit_up is not None and bar.open >= bar.limit_up:
                return self._reject(requested_size, bar.open, "limit_up_buy_blocked", symbol=bar.symbol)
            if not is_buy and bar.limit_down is not None and bar.open <= bar.limit_down:
                return self._reject(requested_size, bar.open, "limit_down_sell_blocked", symbol=bar.symbol)

        price, price_capped = self.slippage_model.apply(
            bar=bar,
            is_buy=is_buy,
            cap_to_limits=rule.enable_limit_check,
            order_size=requested_size,
            volatility=volatility,
        )
        if not rule.enable_slippage:
            price = bar.open
            price_capped = False

        size = self._round_to_lot(abs(requested_size), rule=rule)
        if size < rule.lot_size:
            return self._reject(requested_size, price, "below_lot_size", symbol=bar.symbol, price_capped=price_capped)

        max_fill_shares = None
        status = "filled"
        if rule.enable_volume_limit:
            max_fill_shares = self._round_to_lot(bar.volume * rule.max_volume_participation, rule=rule)
            if max_fill_shares < rule.lot_size:
                return self._reject(
                    requested_size,
                    price,
                    "volume_limit_exceeded",
                    symbol=bar.symbol,
                    price_capped=price_capped,
                    max_fill_shares=max_fill_shares,
                )
            if size > max_fill_shares:
                if not rule.allow_partial_fill:
                    return self._reject(
                        requested_size,
                        price,
                        "volume_limit_exceeded",
                        symbol=bar.symbol,
                        price_capped=price_capped,
                        max_fill_shares=max_fill_shares,
                    )
                size = max_fill_shares
                status = "partially_filled"

        if is_buy:
            size = self._fit_cash(size=size, price=price, cash=cash, symbol=bar.symbol, is_buy=is_buy, rule=rule)
            if size < rule.lot_size:
                return self._reject(
                    requested_size,
                    price,
                    "insufficient_cash",
                    symbol=bar.symbol,
                    price_capped=price_capped,
                    max_fill_shares=max_fill_shares,
                )
        else:
            size = min(size, self._round_to_lot(abs(current_position_size), rule=rule))
            if size < rule.lot_size:
                return self._reject(requested_size, price, "below_lot_size", symbol=bar.symbol, price_capped=price_capped)

        signed_size = size if is_buy else -size
        expected_value = size * price
        fees = calculate_trade_fees(
            side="buy" if is_buy else "sell",
            trade_value=expected_value,
            symbol=bar.symbol,
            asset_type=rule.asset_type,
            schedule=self._fee_schedule(rule),
        )
        return ExecutionDecision(
            status=status,
            requested_size=requested_size,
            adjusted_size=signed_size,
            execution_price=price,
            expected_value=expected_value,
            expected_commission=fees.commission,
            expected_stamp_tax=fees.stamp_tax,
            expected_transfer_fee=fees.transfer_fee,
            expected_total_fee=fees.total_fee,
            price_capped=price_capped,
            slippage_bps=self.slippage_model.estimate_bps(order_size=requested_size, bar=bar, volatility=volatility) if rule.enable_slippage else 0.0,
            max_fill_shares=max_fill_shares,
        )

    def _fit_cash(self, *, size: float, price: float, cash: float, symbol: str, is_buy: bool, rule: MarketRule) -> float:
        candidate = size
        while candidate >= rule.lot_size:
            value = candidate * price
            fees = calculate_trade_fees(
                side="buy" if is_buy else "sell",
                trade_value=value,
                symbol=symbol,
                asset_type=rule.asset_type,
                schedule=self._fee_schedule(rule),
            )
            if value + fees.total_fee <= cash + 1e-9:
                return candidate
            candidate -= rule.lot_size
        return 0.0

    def _round_to_lot(self, size: float, *, rule: MarketRule) -> float:
        if rule.lot_size <= 1:
            return math.floor(size)
        return math.floor(size / rule.lot_size) * rule.lot_size

    def _fee_schedule(self, rule: MarketRule) -> FeeSchedule:
        return FeeSchedule(
            commission_rate=self.commission_model.commission_rate,
            min_commission=rule.min_commission,
            stamp_tax_rate=rule.stamp_tax_rate,
            transfer_fee_rate=rule.transfer_fee_rate,
            etf_min_commission=rule.etf_min_commission,
        )

    def _reject(
        self,
        requested_size: float,
        price: float,
        reason: str,
        *,
        symbol: str = "",
        price_capped: bool = False,
        max_fill_shares: float | None = None,
    ) -> ExecutionDecision:
        logger.warning(
            "order_rejected symbol=%s reason=%s requested_size=%.6f price=%.6f",
            symbol,
            reason,
            float(requested_size),
            float(price),
        )
        return ExecutionDecision(
            status="rejected",
            requested_size=requested_size,
            adjusted_size=0.0,
            execution_price=price,
            expected_value=0.0,
            expected_commission=0.0,
            expected_stamp_tax=0.0,
            expected_transfer_fee=0.0,
            expected_total_fee=0.0,
            reject_reason=reason,
            price_capped=price_capped,
            slippage_bps=self.slippage_model.slippage_bps if self.rule.enable_slippage else 0.0,
            max_fill_shares=max_fill_shares,
        )
