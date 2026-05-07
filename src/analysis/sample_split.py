from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Mapping

import pandas as pd


@dataclass(frozen=True)
class SampleSplit:
    train_start: date
    train_end: date
    test_start: date
    test_end: date

    def to_dict(self) -> dict[str, str]:
        return {
            "train_start": self.train_start.isoformat(),
            "train_end": self.train_end.isoformat(),
            "test_start": self.test_start.isoformat(),
            "test_end": self.test_end.isoformat(),
        }


@dataclass
class SampleComparisonReport:
    train_metrics: dict[str, Any]
    test_metrics: dict[str, Any]
    differences: dict[str, float | None]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "train_metrics": self.train_metrics,
            "test_metrics": self.test_metrics,
            "differences": self.differences,
            "warnings": self.warnings,
        }


def train_test_split_by_date(start: date | str, end: date | str, train_ratio: float = 0.7) -> SampleSplit:
    """Split an inclusive calendar date range into train/test segments."""
    start_date = _date(start)
    end_date = _date(end)
    if start_date >= end_date:
        raise ValueError("start 必须早于 end")
    if not 0 < float(train_ratio) < 1:
        raise ValueError("train_ratio 必须在 0 和 1 之间")

    days = (end_date - start_date).days + 1
    if days < 2:
        raise ValueError("样本区间至少需要 2 天")
    train_days = int(days * float(train_ratio))
    train_days = max(1, min(train_days, days - 1))
    train_end = start_date + timedelta(days=train_days - 1)
    test_start = train_end + timedelta(days=1)
    return SampleSplit(
        train_start=start_date,
        train_end=train_end,
        test_start=test_start,
        test_end=end_date,
    )


def train_test_split_by_cutoff(start: date | str, end: date | str, cutoff_date: date | str) -> SampleSplit:
    """Split an inclusive date range where cutoff_date is the train end date."""
    start_date = _date(start)
    end_date = _date(end)
    cutoff = _date(cutoff_date)
    if start_date >= end_date:
        raise ValueError("start 必须早于 end")
    if cutoff < start_date or cutoff >= end_date:
        raise ValueError("cutoff_date 必须落在 [start, end) 区间内")
    return SampleSplit(
        train_start=start_date,
        train_end=cutoff,
        test_start=cutoff + timedelta(days=1),
        test_end=end_date,
    )


def compare_train_test_performance(
    train_metrics: Mapping[str, Any],
    test_metrics: Mapping[str, Any],
    *,
    decay_threshold: float = 0.5,
    metrics: tuple[str, ...] = ("total_return", "sharpe", "run_score"),
) -> SampleComparisonReport:
    """Compare in-sample and out-of-sample metrics and flag large decay."""
    differences: dict[str, float | None] = {}
    warnings: list[str] = []
    for metric in metrics:
        train_value = _number(train_metrics.get(metric))
        test_value = _number(test_metrics.get(metric))
        differences[metric] = None if train_value is None or test_value is None else float(test_value - train_value)
        if train_value is None or test_value is None or train_value <= 0:
            continue
        retention = test_value / train_value
        if retention < decay_threshold:
            warnings.append(f"{metric}_sample_decay:{retention:.2f}")
    return SampleComparisonReport(
        train_metrics=dict(train_metrics),
        test_metrics=dict(test_metrics),
        differences=differences,
        warnings=warnings,
    )


def _date(value: date | str) -> date:
    return pd.Timestamp(value).date()


def _number(value: Any) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)
