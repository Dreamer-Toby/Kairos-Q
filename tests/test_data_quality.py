from __future__ import annotations

import pandas as pd

from src.data.quality import assess_ohlcv_quality
from tests.conftest import make_mock_ohlcv


def test_quality_normal_data_passes() -> None:
    report = assess_ohlcv_quality("AAA", make_mock_ohlcv(periods=5))

    assert report.status == "ok"
    assert report.errors == []


def test_quality_detects_duplicated_dates() -> None:
    frame = make_mock_ohlcv(periods=3)
    frame = pd.concat([frame, frame.iloc[[0]]]).sort_index()

    report = assess_ohlcv_quality("AAA", frame)

    assert report.status == "error"
    assert "duplicated_dates" in report.errors


def test_quality_detects_missing_close() -> None:
    frame = make_mock_ohlcv(periods=3).drop(columns=["close"])

    report = assess_ohlcv_quality("AAA", frame)

    assert report.status == "error"
    assert "missing_ohlcv_fields" in report.errors


def test_quality_detects_high_below_low() -> None:
    frame = make_mock_ohlcv(periods=3)
    frame.iloc[0, frame.columns.get_loc("high")] = frame.iloc[0]["low"] - 1

    report = assess_ohlcv_quality("AAA", frame)

    assert "high_below_low" in report.errors


def test_quality_detects_close_outside_range() -> None:
    frame = make_mock_ohlcv(periods=3)
    frame.iloc[0, frame.columns.get_loc("close")] = frame.iloc[0]["high"] + 10

    report = assess_ohlcv_quality("AAA", frame)

    assert "close_outside_range" in report.errors


def test_quality_warns_volume_all_zero() -> None:
    frame = make_mock_ohlcv(periods=3)
    frame["volume"] = 0

    report = assess_ohlcv_quality("AAA", frame)

    assert report.status == "warning"
    assert "volume_all_zero" in report.warnings
