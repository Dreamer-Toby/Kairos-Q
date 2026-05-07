from __future__ import annotations

import pandas as pd

from src.data.cleaning import clean_ohlcv_frame, normalize_ohlcv_frame


def test_clean_ohlcv_frame_converts_chinese_columns() -> None:
    raw = pd.DataFrame(
        {
            "日期": ["2024-01-02", "2024-01-03"],
            "开盘": [1.0, 1.1],
            "最高": [1.2, 1.3],
            "最低": [0.9, 1.0],
            "收盘": [1.1, 1.2],
            "成交量": [100, 110],
            "成交额": [1000, 1200],
        }
    )

    cleaned = clean_ohlcv_frame(raw)

    assert list(cleaned.columns) == ["open", "high", "low", "close", "volume", "amount"]
    assert isinstance(cleaned.index, pd.DatetimeIndex)
    assert float(cleaned.loc[pd.Timestamp("2024-01-03"), "close"]) == 1.2


def test_normalize_ohlcv_frame_allows_missing_amount() -> None:
    raw = pd.DataFrame(
        {
            "date": ["2024-01-02"],
            "open": [1.0],
            "high": [1.2],
            "low": [0.9],
            "close": [1.1],
            "volume": [100],
        }
    )

    cleaned = normalize_ohlcv_frame(raw)

    assert list(cleaned.columns) == ["open", "high", "low", "close", "volume"]
