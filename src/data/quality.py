from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

import pandas as pd

from src.data.cleaning import REQUIRED_OHLCV_FIELDS


@dataclass
class DataQualityReport:
    symbol: str
    status: str
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    start_date: str | None = None
    end_date: str | None = None
    row_count: int = 0
    missing_count: int = 0
    duplicated_dates_count: int = 0


def assess_ohlcv_quality(symbol: str, frame: pd.DataFrame) -> DataQualityReport:
    if frame is None or frame.empty:
        return DataQualityReport(symbol=symbol, status="error", errors=["empty_frame"])
    if not isinstance(frame.index, pd.DatetimeIndex):
        return DataQualityReport(symbol=symbol, status="error", errors=["index_not_datetime"])

    warnings: list[str] = []
    errors: list[str] = []
    row_count = len(frame)
    duplicated_dates_count = int(frame.index.duplicated().sum())
    if duplicated_dates_count:
        errors.append("duplicated_dates")
    if not frame.index.is_monotonic_increasing:
        errors.append("not_sorted")

    missing_columns = [field for field in REQUIRED_OHLCV_FIELDS if field not in frame.columns]
    if missing_columns:
        errors.append("missing_ohlcv_fields")
        warnings.append(f"missing_columns:{','.join(missing_columns)}")
        return DataQualityReport(
            symbol=symbol,
            status="error",
            warnings=warnings,
            errors=errors,
            start_date=frame.index.min().strftime("%Y-%m-%d"),
            end_date=frame.index.max().strftime("%Y-%m-%d"),
            row_count=row_count,
            missing_count=int(frame.isna().sum().sum()),
            duplicated_dates_count=duplicated_dates_count,
        )

    close = pd.to_numeric(frame.get("close"), errors="coerce") if "close" in frame.columns else pd.Series(dtype=float)
    open_ = pd.to_numeric(frame.get("open"), errors="coerce") if "open" in frame.columns else pd.Series(dtype=float)
    high = pd.to_numeric(frame.get("high"), errors="coerce") if "high" in frame.columns else pd.Series(dtype=float)
    low = pd.to_numeric(frame.get("low"), errors="coerce") if "low" in frame.columns else pd.Series(dtype=float)
    volume = pd.to_numeric(frame.get("volume"), errors="coerce") if "volume" in frame.columns else pd.Series(dtype=float)

    if close.isna().any():
        errors.append("close_missing")
    if volume.isna().all() or (volume.fillna(0) == 0).all():
        warnings.append("volume_all_zero")
    if (open_ <= 0).any() or (high <= 0).any() or (low <= 0).any() or (close <= 0).any():
        errors.append("non_positive_price")
    if ((high < low).fillna(False)).any():
        errors.append("high_below_low")
    if ((close > high) | (close < low)).fillna(False).any():
        errors.append("close_outside_range")

    missing_count = int(frame.isna().sum().sum())
    status = "error" if errors else ("warning" if warnings else "ok")
    return DataQualityReport(
        symbol=symbol,
        status=status,
        warnings=warnings,
        errors=errors,
        start_date=frame.index.min().strftime("%Y-%m-%d"),
        end_date=frame.index.max().strftime("%Y-%m-%d"),
        row_count=row_count,
        missing_count=missing_count,
        duplicated_dates_count=duplicated_dates_count,
    )


def assess_market_data_quality(market_data: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    rows = [assess_ohlcv_quality(symbol, frame).__dict__ for symbol, frame in market_data.items()]
    return pd.DataFrame(rows)
