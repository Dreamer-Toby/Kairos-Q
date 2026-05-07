from __future__ import annotations

import numpy as np
import pandas as pd

from src.data.signals import SignalStore
from src.factors.base import FactorBase, FactorSpec


class SentimentFactor(FactorBase):
    spec = FactorSpec(
        factor_id="external_sentiment",
        name="External Sentiment",
        description="从 ExternalSignal 存储读取 sentiment 信号，作为另类数据情绪因子。",
        category="alternative_data",
        default_params={"signal_type": "sentiment", "source": "", "db_path": None},
        param_schema={
            "signal_type": {
                "type": "string",
                "label": "信号类型",
                "default": "sentiment",
            },
            "source": {
                "type": "string",
                "label": "来源过滤",
                "default": "",
            },
        },
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        symbols = list(prices)
        if not symbols:
            return pd.Series(dtype="float64", name=self.spec.factor_id)
        try:
            store = SignalStore(self.params.get("db_path"))
            signals = store.read_signals(
                pd.Timestamp(date).strftime("%Y-%m-%d"),
                signal_type=str(self.params.get("signal_type") or "sentiment"),
                source=str(self.params.get("source") or "") or None,
            )
        except Exception:
            signals = []
        values = {symbol: np.nan for symbol in symbols}
        for signal in signals:
            if signal.symbol in values:
                values[signal.symbol] = signal.value * signal.confidence
        return pd.Series(values, dtype="float64", name=self.spec.factor_id)
