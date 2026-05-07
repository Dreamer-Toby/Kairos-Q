from __future__ import annotations

import numpy as np
import pandas as pd

from src.factors.base import FactorBase, FactorSpec


class MomentumFactor(FactorBase):
    spec = FactorSpec(
        factor_id="momentum",
        name="Momentum",
        description="N 日收益率，数值越高表示近期趋势越强。",
        category="momentum",
        default_params={"window": 20},
        param_schema={
            "window": {"type": "int", "label": "窗口天数", "min": 1, "max": 252, "step": 1},
        },
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        window = int(self.params.get("window", 20))
        values: dict[str, float] = {}
        for symbol, frame in prices.items():
            history = self._history_until(frame, date)
            values[symbol] = _momentum_value(history, window)
        return pd.Series(values, dtype="float64", name=self.spec.factor_id)


class VolatilityFactor(FactorBase):
    spec = FactorSpec(
        factor_id="volatility",
        name="Volatility",
        description="N 日收益率标准差，数值越高表示波动越大。",
        category="risk",
        default_params={"window": 20},
        param_schema={
            "window": {"type": "int", "label": "窗口天数", "min": 1, "max": 252, "step": 1},
        },
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        window = int(self.params.get("window", 20))
        values: dict[str, float] = {}
        for symbol, frame in prices.items():
            history = self._history_until(frame, date)
            close = _numeric_close(history)
            returns = close.pct_change().dropna()
            values[symbol] = float(returns.tail(window).std()) if len(returns) >= window else np.nan
        return pd.Series(values, dtype="float64", name=self.spec.factor_id)


class TurnoverFactor(FactorBase):
    spec = FactorSpec(
        factor_id="turnover",
        name="Turnover",
        description="N 日平均换手率；缺少流通股本时用成交量相对变化替代。",
        category="liquidity",
        default_params={"window": 20},
        param_schema={
            "window": {"type": "int", "label": "窗口天数", "min": 1, "max": 252, "step": 1},
        },
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        window = int(self.params.get("window", 20))
        values: dict[str, float] = {}
        for symbol, frame in prices.items():
            history = self._history_until(frame, date)
            values[symbol] = _turnover_value(history, window)
        return pd.Series(values, dtype="float64", name=self.spec.factor_id)


class MeanReversionFactor(FactorBase):
    spec = FactorSpec(
        factor_id="mean_reversion",
        name="Mean Reversion",
        description="收盘价相对 N 日均线偏离度。",
        category="mean_reversion",
        default_params={"window": 20},
        param_schema={
            "window": {"type": "int", "label": "窗口天数", "min": 1, "max": 252, "step": 1},
        },
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        window = int(self.params.get("window", 20))
        values: dict[str, float] = {}
        for symbol, frame in prices.items():
            history = self._history_until(frame, date)
            close = _numeric_close(history)
            if len(close) < window:
                values[symbol] = np.nan
                continue
            moving_average = float(close.tail(window).mean())
            values[symbol] = float(close.iloc[-1] / moving_average - 1.0) if moving_average else np.nan
        return pd.Series(values, dtype="float64", name=self.spec.factor_id)


def _numeric_close(frame: pd.DataFrame) -> pd.Series:
    if "close" not in frame.columns:
        return pd.Series(dtype="float64")
    return pd.to_numeric(frame["close"], errors="coerce").dropna()


def _momentum_value(frame: pd.DataFrame, window: int) -> float:
    close = _numeric_close(frame)
    if len(close) <= window:
        return float("nan")
    base = float(close.iloc[-window - 1])
    return float(close.iloc[-1] / base - 1.0) if base else float("nan")


def _turnover_value(frame: pd.DataFrame, window: int) -> float:
    if "volume" not in frame.columns:
        return float("nan")
    volume = pd.to_numeric(frame["volume"], errors="coerce").dropna()
    if "free_float_shares" in frame.columns:
        shares = pd.to_numeric(frame["free_float_shares"], errors="coerce").replace(0, np.nan)
        turnover = (pd.to_numeric(frame["volume"], errors="coerce") / shares).dropna()
        return float(turnover.tail(window).mean()) if len(turnover) >= window else float("nan")
    changes = volume.pct_change().dropna()
    return float(changes.tail(window).mean()) if len(changes) >= window else float("nan")
