from __future__ import annotations

from dataclasses import dataclass
import math

from src.market.rules import BarState


@dataclass(frozen=True)
class FixedBpsSlippageModel:
    slippage_bps: float = 0.0

    def estimate_bps(self, *, order_size: float = 0.0, bar: BarState | None = None, volatility: float | None = None) -> float:
        return float(self.slippage_bps)

    def apply(
        self,
        *,
        bar: BarState,
        is_buy: bool,
        cap_to_limits: bool = True,
        order_size: float = 0.0,
        volatility: float | None = None,
    ) -> tuple[float, bool]:
        rate = self.estimate_bps(order_size=order_size, bar=bar, volatility=volatility) / 10_000.0
        raw_price = bar.open * (1.0 + rate if is_buy else 1.0 - rate)
        capped = False
        price = raw_price
        if cap_to_limits:
            if is_buy and bar.limit_up is not None and price > bar.limit_up:
                price = bar.limit_up
                capped = True
            if not is_buy and bar.limit_down is not None and price < bar.limit_down:
                price = bar.limit_down
                capped = True
        return price, capped


@dataclass(frozen=True)
class SqrtImpactSlippageModel:
    impact_coefficient: float = 1.0
    min_bps: float = 0.0
    max_bps: float = 100.0
    fallback_bps: float = 0.0

    @property
    def slippage_bps(self) -> float:
        return float(self.fallback_bps)

    def estimate_bps(self, *, order_size: float = 0.0, bar: BarState | None = None, volatility: float | None = None) -> float:
        if bar is None or bar.volume <= 0 or order_size == 0:
            return float(self.fallback_bps)
        sigma = float(volatility or 0.0)
        if sigma <= 0:
            return float(self.fallback_bps)
        participation = min(abs(float(order_size)) / float(bar.volume), 1.0)
        impact_bps = self.impact_coefficient * sigma * math.sqrt(participation) * 10_000.0
        return float(min(max(impact_bps, self.min_bps), self.max_bps))

    def apply(
        self,
        *,
        bar: BarState,
        is_buy: bool,
        cap_to_limits: bool = True,
        order_size: float = 0.0,
        volatility: float | None = None,
    ) -> tuple[float, bool]:
        rate = self.estimate_bps(order_size=order_size, bar=bar, volatility=volatility) / 10_000.0
        raw_price = bar.open * (1.0 + rate if is_buy else 1.0 - rate)
        capped = False
        price = raw_price
        if cap_to_limits:
            if is_buy and bar.limit_up is not None and price > bar.limit_up:
                price = bar.limit_up
                capped = True
            if not is_buy and bar.limit_down is not None and price < bar.limit_down:
                price = bar.limit_down
                capped = True
        return price, capped
