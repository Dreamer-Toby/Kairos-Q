from __future__ import annotations

import numpy as np
import pandas as pd

from src.data.fundamental import FundamentalDataStore
from src.factors.base import FactorBase, FactorSpec


class PEFactor(FactorBase):
    spec = FactorSpec(
        factor_id="pe_ttm",
        name="PE TTM",
        description="TTM 市盈率因子，原始值越低通常越偏价值。",
        category="fundamental",
        default_params={},
        param_schema={},
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        return _fundamental_metric(prices, date, "pe_ttm", self.params.get("db_path"))


class PBFactor(FactorBase):
    spec = FactorSpec(
        factor_id="pb",
        name="PB",
        description="市净率因子，原始值越低通常越偏价值。",
        category="fundamental",
        default_params={},
        param_schema={},
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        return _fundamental_metric(prices, date, "pb", self.params.get("db_path"))


class MarketCapFactor(FactorBase):
    spec = FactorSpec(
        factor_id="market_cap",
        name="Market Cap",
        description="总市值因子，可用于研究规模效应。",
        category="fundamental",
        default_params={},
        param_schema={},
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        return _fundamental_metric(prices, date, "market_cap", self.params.get("db_path"))


def _fundamental_metric(
    prices: dict[str, pd.DataFrame],
    date: pd.Timestamp,
    metric: str,
    db_path: object | None,
) -> pd.Series:
    symbols = list(prices.keys())
    if not symbols:
        return pd.Series(dtype="float64", name=metric)
    try:
        frame = FundamentalDataStore(db_path).latest_as_of(symbols, pd.Timestamp(date))
    except Exception:
        frame = pd.DataFrame()
    if frame.empty or metric not in frame.columns:
        return pd.Series({symbol: np.nan for symbol in symbols}, dtype="float64", name=metric)
    values = frame.set_index("symbol")[metric]
    return pd.to_numeric(values, errors="coerce").reindex(symbols).astype("float64").rename(metric)
