from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

import pandas as pd


@dataclass(frozen=True)
class StrategySpec:
    strategy_id: str
    name: str
    description: str
    default_params: dict[str, Any]
    param_schema: dict[str, dict[str, Any]]
    required_data_fields: list[str]
    supported_frequencies: list[str]
    asset_types: list[str]


@dataclass(frozen=True)
class Signal:
    symbol: str
    score: float | None
    selected: bool
    target_weight: float


@dataclass(frozen=True)
class StrategyDecision:
    date: pd.Timestamp
    target_weights: dict[str, float]
    signals: list[Signal]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["date"] = pd.Timestamp(self.date).strftime("%Y-%m-%d")
        return payload


class StrategyBase(ABC):
    """Base class for pluggable allocation strategies.

    A strategy only sees standardized market data and returns target weights.
    It must not import Streamlit, AKShare or Backtrader.
    """

    spec: StrategySpec

    @abstractmethod
    def generate_target_weights(
        self,
        market_data: Mapping[str, pd.DataFrame],
        current_date: pd.Timestamp,
        symbols: Sequence[str],
        params: Mapping[str, Any],
        state: dict[str, Any],
    ) -> StrategyDecision | None:
        """Return a rebalance decision, or None if no action is needed."""

    def merge_params(self, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        merged = dict(self.spec.default_params)
        if params:
            merged.update(params)
        return merged

