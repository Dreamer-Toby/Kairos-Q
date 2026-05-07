from __future__ import annotations

import pandas as pd


def make_mock_ohlcv(symbol_offset: float = 0.0, periods: int = 80) -> pd.DataFrame:
    dates = pd.bdate_range("2024-01-01", periods=periods)
    base = pd.Series(range(periods), index=dates, dtype=float) + 100.0 + symbol_offset
    return pd.DataFrame(
        {
            "open": base,
            "high": base + 1.0,
            "low": base - 1.0,
            "close": base,
            "volume": 1_000,
            "amount": 10_000,
        },
        index=dates,
    )

