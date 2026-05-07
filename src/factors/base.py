from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import hashlib
import json
from typing import Any, ClassVar, Mapping

import pandas as pd


@dataclass(frozen=True)
class FactorSpec:
    factor_id: str
    name: str
    description: str
    category: str
    default_params: dict[str, Any]
    param_schema: dict[str, dict[str, Any]]


class FactorBase(ABC):
    """Base class for factor research signals.

    A factor consumes standardized market data up to ``date`` and returns one
    value per symbol. It must not import Streamlit, AKShare or Backtrader.
    """

    spec: ClassVar[FactorSpec]

    def __init__(self, **params: Any) -> None:
        self.params = self.merge_params(params)

    def merge_params(self, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
        merged = dict(self.spec.default_params)
        if params:
            merged.update(params)
        return merged

    @property
    def params_hash(self) -> str:
        return factor_params_hash(self.params)

    @abstractmethod
    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        """Return factor values indexed by symbol."""

    def _history_until(self, frame: pd.DataFrame, date: pd.Timestamp) -> pd.DataFrame:
        if frame.empty:
            return frame.copy()
        data = frame.copy()
        data.index = pd.to_datetime(data.index, errors="coerce")
        data = data[~data.index.isna()].sort_index()
        cutoff = pd.Timestamp(date)
        return data.loc[data.index <= cutoff]


def factor_params_hash(params: Mapping[str, Any] | None = None) -> str:
    payload = json.dumps(params or {}, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
