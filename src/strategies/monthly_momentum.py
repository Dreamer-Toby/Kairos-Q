from __future__ import annotations

from typing import Any, Mapping, Sequence

import pandas as pd

from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class MonthlyMomentumRotationStrategy(StrategyBase):
    """Monthly ETF momentum rotation strategy."""

    spec = StrategySpec(
        strategy_id="monthly_momentum_rotation",
        name="MonthlyMomentumRotationStrategy",
        description="每月首个实际交易日按过去 N 日动量选择前 N 个 ETF，并等权持有。",
        default_params={
            "lookback": 60,
            "top_n": 2,
            "rebalance_frequency": "monthly",
            "weighting": "equal",
        },
        param_schema={
            "lookback": {
                "type": "integer",
                "label": "动量回看交易日",
                "min": 5,
                "max": 252,
                "step": 1,
                "default": 60,
            },
            "top_n": {
                "type": "integer",
                "label": "持有数量",
                "min": 1,
                "max": 10,
                "step": 1,
                "default": 2,
            },
            "rebalance_frequency": {
                "type": "select",
                "label": "调仓周期",
                "options": ["monthly"],
                "default": "monthly",
            },
            "weighting": {
                "type": "select",
                "label": "权重方式",
                "options": ["equal"],
                "default": "equal",
            },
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
        lookback = int(merged["lookback"])
        top_n = int(merged["top_n"])
        frequency = str(merged["rebalance_frequency"])
        weighting = str(merged["weighting"])

        if frequency != "monthly":
            raise ValueError("当前 MVP 仅支持 monthly 调仓。")
        if weighting != "equal":
            raise ValueError("当前 MVP 仅支持 equal 权重方式。")
        if lookback <= 0:
            raise ValueError("lookback 必须大于 0。")
        if top_n <= 0:
            raise ValueError("top_n 必须大于 0。")

        current_date = pd.Timestamp(current_date).normalize()
        period_key = current_date.strftime("%Y-%m")
        if state.get("last_rebalance_period") == period_key:
            return None

        scores: dict[str, float] = {}
        for symbol in symbols:
            df = market_data.get(symbol)
            if df is None or df.empty or "close" not in df.columns:
                continue

            history = df.loc[df.index <= current_date]
            if len(history) <= lookback:
                continue

            close_today = float(history["close"].iloc[-1])
            close_past = float(history["close"].iloc[-lookback - 1])
            if close_past <= 0:
                continue
            scores[symbol] = close_today / close_past - 1.0

        if not scores:
            return None

        ranked_symbols = sorted(scores, key=scores.get, reverse=True)
        selected = ranked_symbols[: min(top_n, len(ranked_symbols))]
        target_weight = 1.0 / len(selected) if selected else 0.0

        target_weights = {symbol: 0.0 for symbol in symbols}
        for symbol in selected:
            target_weights[symbol] = target_weight

        signals = [
            Signal(
                symbol=symbol,
                score=scores.get(symbol),
                selected=symbol in selected,
                target_weight=target_weights.get(symbol, 0.0),
            )
            for symbol in symbols
        ]

        state["last_rebalance_period"] = period_key
        return StrategyDecision(
            date=current_date,
            target_weights=target_weights,
            signals=signals,
            reason="monthly momentum rebalance",
        )

