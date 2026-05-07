from __future__ import annotations

import pandas as pd

from src.risk.rules import (
    PortfolioConstraintConfig,
    PortfolioConstraintResult,
    RiskAdjustmentRecord,
    RiskContext,
)
from src.logging import get_logger


logger = get_logger(__name__)


class PortfolioConstraintEngine:
    """Apply portfolio-level risk constraints to target weights."""

    def __init__(self, config: PortfolioConstraintConfig | None = None) -> None:
        self.config = config or PortfolioConstraintConfig()

    def apply(
        self,
        *,
        date: pd.Timestamp,
        raw_target_weights: dict[str, float],
        context: RiskContext,
    ) -> PortfolioConstraintResult:
        raw = {symbol: float(weight) for symbol, weight in raw_target_weights.items()}
        weights = dict(raw)
        adjustments: list[RiskAdjustmentRecord] = []
        rules_applied: list[str] = []

        if not self.config.enabled:
            return PortfolioConstraintResult(raw, weights, [], [])

        if not self.config.allow_short:
            for symbol, weight in list(weights.items()):
                if weight < 0:
                    weights[symbol] = 0.0
                    self._record(adjustments, date, symbol, raw[symbol], weights[symbol], "short_not_allowed", "allow_short")
                    rules_applied.append("allow_short")

        for symbol, weight in list(weights.items()):
            capped = min(weight, self.config.max_position_weight)
            if capped != weight:
                weights[symbol] = capped
                self._record(adjustments, date, symbol, raw[symbol], capped, "max_position_weight", "max_position_weight")
                rules_applied.append("max_position_weight")

        for symbol in self.config.buy_blacklist:
            if symbol in weights:
                current = context.current_weights.get(symbol, 0.0)
                if weights[symbol] > current:
                    weights[symbol] = current
                    self._record(adjustments, date, symbol, raw.get(symbol, 0.0), current, "buy_blacklist", "buy_blacklist")
                    rules_applied.append("buy_blacklist")

        for symbol in self.config.sell_blacklist:
            current = context.current_weights.get(symbol, 0.0)
            if symbol in weights and weights[symbol] < current:
                weights[symbol] = current
                self._record(adjustments, date, symbol, raw.get(symbol, 0.0), current, "sell_blacklist", "sell_blacklist")
                rules_applied.append("sell_blacklist")

        weights = self._apply_total_cap(
            weights=weights,
            cap=min(self.config.max_gross_exposure, 1.0 - self.config.min_cash_weight),
            raw=raw,
            date=date,
            adjustments=adjustments,
            rules_applied=rules_applied,
            rule_name="min_cash_weight",
        )

        if self.config.max_turnover_per_rebalance is not None:
            weights = self._apply_turnover_cap(
                weights=weights,
                raw=raw,
                context=context,
                date=date,
                adjustments=adjustments,
                rules_applied=rules_applied,
            )

        if self.config.enable_drawdown_control and abs(context.current_drawdown) > self.config.max_drawdown_limit:
            total_weight = sum(max(weight, 0.0) for weight in weights.values())
            if total_weight > self.config.drawdown_risk_target_weight:
                weights = self._apply_total_cap(
                    weights=weights,
                    cap=self.config.drawdown_risk_target_weight,
                    raw=raw,
                    date=date,
                    adjustments=adjustments,
                    rules_applied=rules_applied,
                    rule_name="drawdown_control",
                )

        return PortfolioConstraintResult(
            raw_target_weights=raw,
            constrained_target_weights=weights,
            adjustments=adjustments,
            rules_applied=sorted(set(rules_applied)),
        )

    def _apply_total_cap(
        self,
        *,
        weights: dict[str, float],
        cap: float,
        raw: dict[str, float],
        date: pd.Timestamp,
        adjustments: list[RiskAdjustmentRecord],
        rules_applied: list[str],
        rule_name: str,
    ) -> dict[str, float]:
        total = sum(max(weight, 0.0) for weight in weights.values())
        if cap < 0:
            cap = 0.0
        if total <= cap or total == 0:
            return weights
        scale = cap / total
        updated: dict[str, float] = {}
        for symbol, weight in weights.items():
            new_weight = weight * scale
            updated[symbol] = new_weight
            if new_weight != weight:
                self._record(adjustments, date, symbol, raw.get(symbol, 0.0), new_weight, rule_name, rule_name)
        rules_applied.append(rule_name)
        return updated

    def _apply_turnover_cap(
        self,
        *,
        weights: dict[str, float],
        raw: dict[str, float],
        context: RiskContext,
        date: pd.Timestamp,
        adjustments: list[RiskAdjustmentRecord],
        rules_applied: list[str],
    ) -> dict[str, float]:
        all_symbols = set(weights) | set(context.current_weights)
        turnover = sum(abs(weights.get(symbol, 0.0) - context.current_weights.get(symbol, 0.0)) for symbol in all_symbols) / 2.0
        cap = self.config.max_turnover_per_rebalance
        if cap is None or turnover <= cap or turnover == 0:
            return weights

        scale = cap / turnover
        updated: dict[str, float] = {}
        for symbol in all_symbols:
            current = context.current_weights.get(symbol, 0.0)
            target = weights.get(symbol, 0.0)
            new_weight = current + (target - current) * scale
            updated[symbol] = new_weight
            if new_weight != target:
                self._record(adjustments, date, symbol, raw.get(symbol, 0.0), new_weight, "max_turnover_per_rebalance", "max_turnover_per_rebalance")
        rules_applied.append("max_turnover_per_rebalance")
        return updated

    def _record(
        self,
        adjustments: list[RiskAdjustmentRecord],
        date: pd.Timestamp,
        symbol: str,
        raw_weight: float,
        constrained_weight: float,
        reason: str,
        rule_name: str,
    ) -> None:
        adjustments.append(
            RiskAdjustmentRecord(
                date=pd.Timestamp(date).strftime("%Y-%m-%d"),
                symbol=symbol,
                raw_weight=float(raw_weight),
                constrained_weight=float(constrained_weight),
                reason=reason,
                rule_name=rule_name,
            )
        )
        logger.info(
            "risk_adjustment date=%s symbol=%s rule=%s raw_weight=%.6f constrained_weight=%.6f",
            pd.Timestamp(date).strftime("%Y-%m-%d"),
            symbol,
            rule_name,
            float(raw_weight),
            float(constrained_weight),
        )
