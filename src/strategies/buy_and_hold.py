from __future__ import annotations

from typing import Any, Mapping, Sequence

import pandas as pd

from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class BuyAndHoldStrategy(StrategyBase):
    """Minimal strategy used to verify the plugin mechanism."""

    spec = StrategySpec(
        strategy_id="buy_and_hold",
        name="BuyAndHoldStrategy",
        description="首个可交易日等权买入传入标的池，之后持有不动。",
        default_params={"weighting": "equal"},
        param_schema={
            "weighting": {
                "type": "select",
                "label": "权重方式",
                "options": ["equal"],
                "default": "equal",
            }
        },
        required_data_fields=["open", "high", "low", "close", "volume", "amount"],
        supported_frequencies=["daily"],
        asset_types=["etf"],
    )

    def generate_target_weights(
        self,
        market_data: Mapping[str, pd.DataFrame],
        current_date: pd.Timestamp,
        symbols: Sequence[str],
        params: Mapping[str, Any],
        state: dict[str, Any],
    ) -> StrategyDecision | None:
        merged = self.merge_params(params)
        if merged["weighting"] != "equal":
            raise ValueError("当前 MVP 仅支持 equal 权重方式。")
        if state.get("invested"):
            return None

        current_date = pd.Timestamp(current_date).normalize()
        tradable_symbols = [
            symbol
            for symbol in symbols
            if symbol in market_data
            and not market_data[symbol].loc[market_data[symbol].index <= current_date].empty
        ]
        if not tradable_symbols:
            return None

        target_weight = 1.0 / len(tradable_symbols)
        target_weights = {symbol: 0.0 for symbol in symbols}
        for symbol in tradable_symbols:
            target_weights[symbol] = target_weight

        state["invested"] = True
        signals = [
            Signal(
                symbol=symbol,
                score=None,
                selected=symbol in tradable_symbols,
                target_weight=target_weights[symbol],
            )
            for symbol in symbols
        ]
        return StrategyDecision(
            date=current_date,
            target_weights=target_weights,
            signals=signals,
            reason="initial equal-weight buy and hold",
        )

