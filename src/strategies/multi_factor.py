from __future__ import annotations

from typing import Any, Mapping, Sequence
import json

import numpy as np
import pandas as pd

from src.factors import default_registry as default_factor_registry
from src.optimization import (
    OptimizationConstraints,
    get_optimizer,
    ledoit_wolf_shrinkage,
    returns_from_prices,
    sample_covariance,
)
from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class MultiFactorStrategy(StrategyBase):
    """Compose registered factors into alpha scores and optimize target weights."""

    spec = StrategySpec(
        strategy_id="multi_factor",
        name="MultiFactorStrategy",
        description="从 FactorRegistry 读取因子，标准化合成 alpha，并通过组合优化器生成目标权重。",
        default_params={
            "factor_ids": "momentum,mean_reversion",
            "factor_weights": '{"momentum": 1.0, "mean_reversion": 1.0}',
            "factor_params": "{}",
            "optimizer": "equal_weight",
            "normalization_method": "zscore",
            "covariance_method": "sample",
            "covariance_lookback": 60,
            "rebalance_frequency": "monthly",
            "min_weight": 0.0,
            "max_weight": 1.0,
            "long_only": True,
        },
        param_schema={
            "factor_ids": {
                "type": "string",
                "label": "因子 ID，逗号分隔",
                "default": "momentum,mean_reversion",
            },
            "factor_weights": {
                "type": "string",
                "label": "因子权重 JSON",
                "default": '{"momentum": 1.0, "mean_reversion": 1.0}',
            },
            "factor_params": {
                "type": "string",
                "label": "因子参数 JSON",
                "default": "{}",
            },
            "optimizer": {
                "type": "select",
                "label": "组合优化器",
                "options": ["equal_weight", "min_variance", "risk_parity", "max_sharpe"],
                "default": "equal_weight",
            },
            "normalization_method": {
                "type": "select",
                "label": "因子标准化",
                "options": ["zscore", "rank"],
                "default": "zscore",
            },
            "covariance_method": {
                "type": "select",
                "label": "协方差估计",
                "options": ["sample", "ledoit_wolf"],
                "default": "sample",
            },
            "covariance_lookback": {
                "type": "integer",
                "label": "协方差回看交易日",
                "min": 5,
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
            "min_weight": {
                "type": "number",
                "label": "优化器最小权重",
                "min": 0.0,
                "max": 1.0,
                "step": 0.01,
                "default": 0.0,
            },
            "max_weight": {
                "type": "number",
                "label": "优化器最大权重",
                "min": 0.0,
                "max": 1.0,
                "step": 0.01,
                "default": 1.0,
            },
            "long_only": {
                "type": "boolean",
                "label": "仅做多",
                "default": True,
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

        factor_ids = _parse_factor_ids(merged.get("factor_ids"))
        if not factor_ids:
            return None
        factor_weights = _parse_json_mapping(merged.get("factor_weights"))
        factor_params = _parse_json_mapping(merged.get("factor_params"))
        registry = default_factor_registry()
        factor_frames: list[pd.Series] = []
        for factor_id in factor_ids:
            params_for_factor = factor_params.get(factor_id, {})
            if not isinstance(params_for_factor, Mapping):
                params_for_factor = {}
            factor = registry.create(factor_id, **dict(params_for_factor))
            values = factor.compute(dict(market_data), current_date).reindex(list(symbols))
            normalized = _normalize_factor(values, str(merged["normalization_method"]))
            factor_frames.append(normalized * float(factor_weights.get(factor_id, 1.0)))

        if not factor_frames:
            return None
        alpha = pd.concat(factor_frames, axis=1).sum(axis=1, min_count=1).replace([np.inf, -np.inf], np.nan).dropna()
        alpha = alpha[alpha.index.isin(symbols)]
        if alpha.empty:
            return None

        returns = returns_from_prices(dict(market_data), int(merged["covariance_lookback"]), current_date)
        returns = returns.reindex(columns=alpha.index).dropna(how="all")
        if returns.empty:
            cov_matrix = pd.DataFrame(np.eye(len(alpha)), index=alpha.index, columns=alpha.index)
        elif str(merged["covariance_method"]) == "ledoit_wolf":
            cov_matrix = ledoit_wolf_shrinkage(returns).reindex(index=alpha.index, columns=alpha.index).fillna(0.0)
        else:
            cov_matrix = sample_covariance(returns).reindex(index=alpha.index, columns=alpha.index).fillna(0.0)

        optimizer = get_optimizer(str(merged["optimizer"]))
        weights = optimizer.optimize(
            alpha,
            cov_matrix,
            OptimizationConstraints(
                min_weight=float(merged["min_weight"]),
                max_weight=float(merged["max_weight"]),
                long_only=bool(merged["long_only"]),
            ),
        )

        target_weights = {symbol: 0.0 for symbol in symbols}
        for symbol, weight in weights.items():
            if symbol in target_weights:
                target_weights[symbol] = float(weight)

        _mark_rebalanced(frequency, current_date, state)
        return StrategyDecision(
            date=current_date,
            target_weights=target_weights,
            signals=[
                Signal(
                    symbol=symbol,
                    score=float(alpha[symbol]) if symbol in alpha.index and pd.notna(alpha[symbol]) else None,
                    selected=float(target_weights.get(symbol, 0.0)) > 0,
                    target_weight=float(target_weights.get(symbol, 0.0)),
                )
                for symbol in symbols
            ],
            reason=f"multi-factor {merged['optimizer']} rebalance",
        )


def _normalize_factor(values: pd.Series, method: str) -> pd.Series:
    series = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan)
    if method == "rank":
        ranked = series.rank(pct=True)
        return ranked * 2.0 - 1.0
    if method != "zscore":
        raise ValueError("normalization_method 必须是 zscore 或 rank")
    mean = series.mean()
    std = series.std()
    if pd.isna(std) or std == 0:
        return pd.Series(0.0, index=series.index)
    return (series - mean) / std


def _parse_factor_ids(value: Any) -> list[str]:
    if isinstance(value, str):
        raw = value.replace("，", ",").replace("\n", ",").split(",")
    else:
        raw = list(value or [])
    return list(dict.fromkeys(str(item).strip() for item in raw if str(item).strip()))


def _parse_json_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if value is None:
        return {}
    text = str(value).strip()
    if not text:
        return {}
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("JSON 参数必须是对象")
    return parsed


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
