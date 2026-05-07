from __future__ import annotations

from typing import Any, Mapping, Sequence

import pandas as pd

from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class EqualWeightRebalanceStrategy(StrategyBase):
    """Rebalance the selected universe to equal weights."""

    spec = StrategySpec(
        strategy_id="equal_weight_rebalance",
        name="EqualWeightRebalanceStrategy",
        description="按固定周期将标的池调回等权，可作为研究基线和 sanity check。",
        default_params={
            "rebalance_frequency": "monthly",
            "target_symbols": "",
        },
        param_schema={
            "rebalance_frequency": {
                "type": "select",
                "label": "调仓周期",
                "options": ["monthly", "daily"],
                "default": "monthly",
            },
            "target_symbols": {
                "type": "string",
                "label": "目标标的，可留空",
                "default": "",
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
        current_date = pd.Timestamp(current_date).normalize()
        frequency = str(merged["rebalance_frequency"])
        if not _should_rebalance(frequency, current_date, state):
            return None

        requested_symbols = _parse_target_symbols(merged.get("target_symbols"), symbols)
        tradable_symbols = [
            symbol
            for symbol in requested_symbols
            if symbol in symbols and _has_history(market_data.get(symbol), current_date)
        ]
        if not tradable_symbols:
            return None

        target_weight = 1.0 / len(tradable_symbols)
        target_weights = {symbol: 0.0 for symbol in symbols}
        for symbol in tradable_symbols:
            target_weights[symbol] = target_weight

        _mark_rebalanced(frequency, current_date, state)
        return StrategyDecision(
            date=current_date,
            target_weights=target_weights,
            signals=[
                Signal(
                    symbol=symbol,
                    score=None,
                    selected=symbol in tradable_symbols,
                    target_weight=target_weights.get(symbol, 0.0),
                )
                for symbol in symbols
            ],
            reason=f"{frequency} equal-weight rebalance",
        )


class MovingAverageTrendStrategy(StrategyBase):
    """Equal-weight symbols whose short moving average is above the long average."""

    spec = StrategySpec(
        strategy_id="moving_average_trend",
        name="MovingAverageTrendStrategy",
        description="短均线高于长均线时持有，多个满足条件的标的等权，否则空仓。",
        default_params={
            "short_window": 20,
            "long_window": 60,
            "rebalance_frequency": "monthly",
            "weighting_method": "equal_weight",
        },
        param_schema={
            "short_window": {
                "type": "integer",
                "label": "短均线窗口",
                "min": 2,
                "max": 252,
                "step": 1,
                "default": 20,
            },
            "long_window": {
                "type": "integer",
                "label": "长均线窗口",
                "min": 3,
                "max": 504,
                "step": 1,
                "default": 60,
            },
            "rebalance_frequency": {
                "type": "select",
                "label": "调仓周期",
                "options": ["monthly", "daily"],
                "default": "monthly",
            },
            "weighting_method": {
                "type": "select",
                "label": "权重方式",
                "options": ["equal_weight"],
                "default": "equal_weight",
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
        short_window = int(merged["short_window"])
        long_window = int(merged["long_window"])
        frequency = str(merged["rebalance_frequency"])
        weighting_method = str(merged["weighting_method"])
        if short_window <= 0 or long_window <= 0:
            raise ValueError("均线窗口必须大于 0。")
        if short_window >= long_window:
            raise ValueError("short_window 必须小于 long_window。")
        if weighting_method != "equal_weight":
            raise ValueError("当前 MVP 仅支持 equal_weight 权重方式。")

        current_date = pd.Timestamp(current_date).normalize()
        if not _should_rebalance(frequency, current_date, state):
            return None

        scores: dict[str, float] = {}
        selected: list[str] = []
        for symbol in symbols:
            history = _history_until(market_data.get(symbol), current_date)
            if history.empty or len(history) < long_window:
                continue
            short_ma = float(history["close"].tail(short_window).mean())
            long_ma = float(history["close"].tail(long_window).mean())
            score = short_ma / long_ma - 1.0 if long_ma > 0 else 0.0
            scores[symbol] = score
            if short_ma > long_ma:
                selected.append(symbol)

        if not scores:
            return None

        target_weights = {symbol: 0.0 for symbol in symbols}
        if selected:
            weight = 1.0 / len(selected)
            for symbol in selected:
                target_weights[symbol] = weight

        _mark_rebalanced(frequency, current_date, state)
        return StrategyDecision(
            date=current_date,
            target_weights=target_weights,
            signals=[
                Signal(
                    symbol=symbol,
                    score=scores.get(symbol),
                    selected=symbol in selected,
                    target_weight=target_weights.get(symbol, 0.0),
                )
                for symbol in symbols
            ],
            reason="moving average trend rebalance",
        )


class VolatilityAdjustedMomentumStrategy(StrategyBase):
    """Momentum rotation with a simple volatility adjustment."""

    spec = StrategySpec(
        strategy_id="volatility_adjusted_momentum",
        name="VolatilityAdjustedMomentumStrategy",
        description="用动量除以波动率排序，选择 top_n，并按逆波动率分配权重。",
        default_params={
            "lookback": 60,
            "volatility_window": 60,
            "top_n": 2,
            "rebalance_frequency": "monthly",
            "weighting_method": "inverse_volatility",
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
            "volatility_window": {
                "type": "integer",
                "label": "波动率窗口",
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
                "options": ["monthly", "daily"],
                "default": "monthly",
            },
            "weighting_method": {
                "type": "select",
                "label": "权重方式",
                "options": ["inverse_volatility", "equal_weight"],
                "default": "inverse_volatility",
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
        volatility_window = int(merged["volatility_window"])
        top_n = int(merged["top_n"])
        frequency = str(merged["rebalance_frequency"])
        weighting_method = str(merged["weighting_method"])
        if lookback <= 0 or volatility_window <= 1 or top_n <= 0:
            raise ValueError("lookback、volatility_window 和 top_n 必须为正数。")
        if weighting_method not in {"inverse_volatility", "equal_weight"}:
            raise ValueError("当前 MVP 仅支持 inverse_volatility 或 equal_weight。")

        current_date = pd.Timestamp(current_date).normalize()
        if not _should_rebalance(frequency, current_date, state):
            return None

        scores: dict[str, float] = {}
        volatility: dict[str, float] = {}
        min_history = max(lookback + 1, volatility_window + 1)
        for symbol in symbols:
            history = _history_until(market_data.get(symbol), current_date)
            if history.empty or len(history) < min_history:
                continue
            close = history["close"].astype(float)
            close_today = float(close.iloc[-1])
            close_past = float(close.iloc[-lookback - 1])
            if close_past <= 0:
                continue
            returns = close.pct_change().tail(volatility_window).dropna()
            vol = float(returns.std())
            if pd.isna(vol) or vol <= 0:
                continue
            momentum = close_today / close_past - 1.0
            scores[symbol] = momentum / vol
            volatility[symbol] = vol

        if not scores:
            return None

        ranked = sorted(scores, key=scores.get, reverse=True)
        selected = ranked[: min(top_n, len(ranked))]
        target_weights = {symbol: 0.0 for symbol in symbols}
        if weighting_method == "equal_weight":
            weight = 1.0 / len(selected)
            for symbol in selected:
                target_weights[symbol] = weight
        else:
            inverse_vol = {symbol: 1.0 / volatility[symbol] for symbol in selected if volatility[symbol] > 0}
            total_inverse_vol = sum(inverse_vol.values())
            if total_inverse_vol <= 0:
                return None
            for symbol, value in inverse_vol.items():
                target_weights[symbol] = value / total_inverse_vol

        _mark_rebalanced(frequency, current_date, state)
        return StrategyDecision(
            date=current_date,
            target_weights=target_weights,
            signals=[
                Signal(
                    symbol=symbol,
                    score=scores.get(symbol),
                    selected=symbol in selected,
                    target_weight=target_weights.get(symbol, 0.0),
                )
                for symbol in symbols
            ],
            reason="volatility-adjusted momentum rebalance",
        )


def _should_rebalance(frequency: str, current_date: pd.Timestamp, state: dict[str, Any]) -> bool:
    if frequency == "daily":
        return True
    if frequency != "monthly":
        raise ValueError("当前 MVP 仅支持 monthly 或 daily 调仓。")
    period_key = current_date.strftime("%Y-%m")
    return state.get("last_rebalance_period") != period_key


def _mark_rebalanced(frequency: str, current_date: pd.Timestamp, state: dict[str, Any]) -> None:
    if frequency == "monthly":
        state["last_rebalance_period"] = current_date.strftime("%Y-%m")


def _parse_target_symbols(value: Any, symbols: Sequence[str]) -> list[str]:
    if value is None or value == "":
        return list(symbols)
    if isinstance(value, str):
        raw_items = value.replace("，", ",").replace("\n", ",").split(",")
    else:
        raw_items = list(value)
    parsed = [str(item).strip() for item in raw_items if str(item).strip()]
    return list(dict.fromkeys(parsed)) or list(symbols)


def _has_history(frame: pd.DataFrame | None, current_date: pd.Timestamp) -> bool:
    return not _history_until(frame, current_date).empty


def _history_until(frame: pd.DataFrame | None, current_date: pd.Timestamp) -> pd.DataFrame:
    if frame is None or frame.empty or "close" not in frame.columns:
        return pd.DataFrame()
    return frame.loc[frame.index <= current_date]
