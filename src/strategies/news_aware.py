from __future__ import annotations

from typing import Any, Mapping, Sequence

import pandas as pd

from src.data.signals import SignalStore
from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class NewsAwareStrategy(StrategyBase):
    """Example strategy showing how external signals can be consumed safely."""

    spec = StrategySpec(
        strategy_id="news_aware",
        name="News Aware",
        description="读取 ExternalSignal 情绪信号，选择置信加权分数最高的标的等权配置。",
        default_params={"signal_type": "sentiment", "top_n": 3, "min_score": 0.0, "db_path": None},
        param_schema={
            "signal_type": {"type": "string", "label": "信号类型", "default": "sentiment"},
            "top_n": {"type": "integer", "label": "持仓数量", "min": 1, "max": 20, "step": 1, "default": 3},
            "min_score": {"type": "number", "label": "最低信号分数", "min": -1.0, "max": 1.0, "step": 0.05, "default": 0.0},
        },
        required_data_fields=["open", "high", "low", "close", "volume"],
        supported_frequencies=["daily"],
        asset_types=["etf", "stock"],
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
        try:
            signals = SignalStore(merged.get("db_path")).read_signals(
                pd.Timestamp(current_date).strftime("%Y-%m-%d"),
                signal_type=str(merged.get("signal_type") or "sentiment"),
            )
        except Exception:
            signals = []
        scores = {symbol: 0.0 for symbol in symbols}
        for external_signal in signals:
            if external_signal.symbol in scores:
                scores[external_signal.symbol] = max(
                    scores[external_signal.symbol],
                    external_signal.value * external_signal.confidence,
                )
        selected = [
            symbol
            for symbol, score in sorted(scores.items(), key=lambda item: item[1], reverse=True)
            if score >= float(merged.get("min_score", 0.0)) and symbol in market_data
        ][: int(merged.get("top_n", 3))]
        if not selected:
            return None
        weight = 1.0 / len(selected)
        target_weights = {symbol: (weight if symbol in selected else 0.0) for symbol in symbols}
        return StrategyDecision(
            date=pd.Timestamp(current_date).normalize(),
            target_weights=target_weights,
            signals=[
                Signal(symbol=symbol, score=float(scores.get(symbol, 0.0)), selected=symbol in selected, target_weight=target_weights[symbol])
                for symbol in symbols
            ],
            reason="external sentiment signal selection",
        )
