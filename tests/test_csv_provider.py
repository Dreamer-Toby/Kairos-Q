from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src.data import CSVDataProvider, REQUIRED_OHLCV_FIELDS, get_data_provider
from src.data.csv_provider import CSVDataError


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")


def test_csv_provider_reads_standard_english_columns(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "510300.csv",
        [
            {"date": "2024-01-02", "open": 10, "high": 11, "low": 9, "close": 10.5, "volume": 1000, "amount": 10000},
            {"date": "2024-01-03", "open": 10.5, "high": 12, "low": 10, "close": 11, "volume": 1100, "amount": 12100},
        ],
    )

    data = CSVDataProvider(tmp_path).get_history(["510300"], date(2024, 1, 1), date(2024, 1, 31))
    frame = data["510300"]

    assert isinstance(frame.index, pd.DatetimeIndex)
    assert list(frame.columns) == [*REQUIRED_OHLCV_FIELDS, "amount"]
    assert frame.index.is_monotonic_increasing
    assert not frame.index.has_duplicates
    assert float(frame.loc[pd.Timestamp("2024-01-03"), "close"]) == 11


def test_csv_provider_reads_akshare_chinese_columns(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "510500.csv",
        [
            {"日期": "2024-01-02", "开盘": 20, "最高": 21, "最低": 19, "收盘": 20.5, "成交量": 2000, "成交额": 40000},
            {"日期": "2024-01-03", "开盘": 20.5, "最高": 22, "最低": 20, "收盘": 21, "成交量": 2100, "成交额": 44100},
        ],
    )

    frame = CSVDataProvider(tmp_path).get_history(["510500"], date(2024, 1, 1), date(2024, 1, 31))["510500"]

    assert isinstance(frame.index, pd.DatetimeIndex)
    assert list(frame.columns) == [*REQUIRED_OHLCV_FIELDS, "amount"]
    assert float(frame.loc[pd.Timestamp("2024-01-02"), "open"]) == 20


def test_csv_provider_supports_date_filtering(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "510300.csv",
        [
            {"date": "2024-01-02", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 1000},
            {"date": "2024-01-03", "open": 11, "high": 12, "low": 10, "close": 11, "volume": 1100},
            {"date": "2024-01-04", "open": 12, "high": 13, "low": 11, "close": 12, "volume": 1200},
        ],
    )

    frame = CSVDataProvider(tmp_path).get_history(["510300"], date(2024, 1, 3), date(2024, 1, 4))["510300"]

    assert list(frame.index) == [pd.Timestamp("2024-01-03"), pd.Timestamp("2024-01-04")]


def test_csv_provider_raises_clear_error_when_close_missing(tmp_path: Path) -> None:
    _write_csv(
        tmp_path / "510300.csv",
        [{"date": "2024-01-02", "open": 10, "high": 11, "low": 9, "volume": 1000}],
    )

    with pytest.raises(CSVDataError, match="close"):
        CSVDataProvider(tmp_path).get_history(["510300"], date(2024, 1, 1), date(2024, 1, 31))


def test_csv_provider_raises_clear_error_when_file_missing(tmp_path: Path) -> None:
    with pytest.raises(CSVDataError, match="CSV 文件不存在"):
        CSVDataProvider(tmp_path).get_history(["510300"], date(2024, 1, 1), date(2024, 1, 31))


def test_data_provider_factory_creates_csv_provider() -> None:
    provider = get_data_provider("csv")

    assert isinstance(provider, CSVDataProvider)
