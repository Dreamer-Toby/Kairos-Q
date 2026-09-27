from __future__ import annotations

from typing import Mapping

import pandas as pd


REQUIRED_OHLCV_FIELDS = ["open", "high", "low", "close", "volume"]
DAILY_NUMERIC_FIELDS = ["amplitude", "pct_change", "change", "turnover_rate", "prev_close", "adj_close", "dividends", "stock_splits", "capital_gains", "raw_open", "raw_high", "raw_low", "raw_close"]
OPTIONAL_OHLCV_FIELDS = ["amount", *DAILY_NUMERIC_FIELDS, "limit_up", "limit_down", "is_suspended", "is_tradable"]
STANDARD_OHLCV_FIELDS = [*REQUIRED_OHLCV_FIELDS, *OPTIONAL_OHLCV_FIELDS]

CHINESE_OHLCV_FIELD_MAP: Mapping[str, str] = {
    "日期": "date",
    "时间": "date",
    "开盘": "open",
    "最高": "high",
    "最低": "low",
    "收盘": "close",
    "成交量": "volume",
    "成交额": "amount",
    "振幅": "amplitude",
    "涨跌幅": "pct_change",
    "涨跌额": "change",
    "换手率": "turnover_rate",
    "昨收": "prev_close",
    "涨停价": "limit_up",
    "跌停价": "limit_down",
    "是否停牌": "is_suspended",
    "是否可交易": "is_tradable",
}


class OHLCVValidationError(ValueError):
    """Raised when market data cannot satisfy the standard OHLCV contract."""


def normalize_ohlcv_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Normalize Chinese or English OHLCV columns and validate the contract."""
    if raw is None or raw.empty:
        raise OHLCVValidationError("行情数据为空，无法清洗。")

    df = raw.copy()
    df = df.rename(columns=CHINESE_OHLCV_FIELD_MAP)
    df.columns = [str(col).strip().lower() for col in df.columns]

    if "date" not in df.columns:
        if isinstance(df.index, pd.DatetimeIndex):
            df = df.reset_index().rename(columns={df.index.name or "index": "date"})
        else:
            raise OHLCVValidationError("行情数据缺少日期字段。")

    required = ["date", *REQUIRED_OHLCV_FIELDS]
    missing = [field for field in required if field not in df.columns]
    if missing:
        raise OHLCVValidationError(f"行情数据缺少必要字段: {', '.join(missing)}")

    selected_columns = [field for field in ["date", *STANDARD_OHLCV_FIELDS] if field in df.columns]
    df = df[selected_columns].copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    if df["date"].isna().any():
        raise OHLCVValidationError("行情数据存在无法解析的日期。")

    numeric_fields = ["open", "high", "low", "close", "volume", "amount", *DAILY_NUMERIC_FIELDS, "limit_up", "limit_down"]
    for field in [field for field in numeric_fields if field in df.columns]:
        df[field] = pd.to_numeric(df[field], errors="coerce")

    for field in REQUIRED_OHLCV_FIELDS:
        if df[field].isna().any():
            raise OHLCVValidationError(f"行情数据字段 {field} 存在空值或非数值。")
    if "amount" in df.columns:
        df["amount"] = df["amount"].fillna(0)

    df = df.sort_values("date")
    if df["date"].duplicated().any():
        raise OHLCVValidationError("行情数据日期存在重复。")

    df = df.set_index("date")
    df.index = pd.DatetimeIndex(df.index)
    df.index.name = "date"
    return validate_ohlcv_frame(df)


def validate_ohlcv_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Validate a standardized OHLCV frame and return ordered standard columns."""
    if df is None or df.empty:
        raise OHLCVValidationError("行情数据为空。")
    if not isinstance(df.index, pd.DatetimeIndex):
        raise OHLCVValidationError("行情数据索引必须是 DatetimeIndex。")
    if df.index.hasnans:
        raise OHLCVValidationError("行情数据索引存在无法解析的日期。")
    if not df.index.is_monotonic_increasing:
        raise OHLCVValidationError("行情数据索引必须按日期升序排列。")
    if df.index.has_duplicates:
        raise OHLCVValidationError("行情数据索引日期不能重复。")

    missing = [field for field in REQUIRED_OHLCV_FIELDS if field not in df.columns]
    if missing:
        raise OHLCVValidationError(f"行情数据缺少必要字段: {', '.join(missing)}")

    result = df.copy()
    for field in REQUIRED_OHLCV_FIELDS:
        result[field] = pd.to_numeric(result[field], errors="coerce")
        if result[field].isna().any():
            raise OHLCVValidationError(f"行情数据字段 {field} 存在空值或非数值。")

    if result["close"].isna().any():
        raise OHLCVValidationError("行情数据 close 字段不能为空。")
    if "amount" in result.columns:
        result["amount"] = pd.to_numeric(result["amount"], errors="coerce").fillna(0)
    for field in [*DAILY_NUMERIC_FIELDS, "limit_up", "limit_down"]:
        if field in result.columns:
            result[field] = pd.to_numeric(result[field], errors="coerce")
    for field in ["is_suspended", "is_tradable"]:
        if field in result.columns:
            result[field] = result[field].map(_to_bool)

    result.index.name = "date"
    ordered_columns = [field for field in STANDARD_OHLCV_FIELDS if field in result.columns]
    return result[ordered_columns]


def clean_ohlcv_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Backward-compatible alias for normalizing market data."""
    return normalize_ohlcv_frame(raw)


def _to_bool(value: object) -> bool | None:
    if pd.isna(value):
        return None
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "y", "是", "停牌", "不可交易"}
    return bool(value)
