from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

import pandas as pd

from src.analysis.multiple_testing import deflated_sharpe_ratio


@dataclass
class OverfitResult:
    risk_level: str
    reasons: list[str]
    signals: dict[str, Any]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "risk_level": self.risk_level,
            "reasons": self.reasons,
            "signals": self.signals,
            "warnings": self.warnings,
        }


class OverfitDetector:
    """Rule-based overfitting detector for batch and walk-forward analysis."""

    def __init__(self, *, decay_threshold: float = 0.6, sharpe_warning_threshold: float = 0.5) -> None:
        self.decay_threshold = float(decay_threshold)
        self.sharpe_warning_threshold = float(sharpe_warning_threshold)

    def detect(
        self,
        *,
        train_metrics: Mapping[str, Any] | None = None,
        test_metrics: Mapping[str, Any] | None = None,
        batch_summary: pd.DataFrame | None = None,
        metric: str = "run_score",
        deflated_sharpe: float | None = None,
        num_trials: int | None = None,
    ) -> OverfitResult:
        reasons: list[str] = []
        signals: dict[str, Any] = {}

        if train_metrics is not None and test_metrics is not None:
            decay_signal = self._sample_decay_signal(train_metrics, test_metrics, metric=metric)
            signals["sample_decay"] = decay_signal
            if decay_signal["flag"]:
                reasons.append(decay_signal["message"])

        if batch_summary is not None and not batch_summary.empty and metric in batch_summary.columns:
            gap_signal = self._parameter_gap_signal(batch_summary, metric=metric)
            signals["parameter_gap"] = gap_signal
            if gap_signal["flag"]:
                reasons.append(gap_signal["message"])
            if deflated_sharpe is None:
                best_sharpe = pd.to_numeric(batch_summary.get("sharpe", pd.Series(dtype=float)), errors="coerce").dropna()
                if not best_sharpe.empty:
                    trials = int(num_trials or len(batch_summary))
                    deflated_sharpe = deflated_sharpe_ratio(float(best_sharpe.max()), trials, observations=max(len(batch_summary), 2))

        if deflated_sharpe is not None:
            signals["deflated_sharpe_ratio"] = float(deflated_sharpe)
            if float(deflated_sharpe) < self.sharpe_warning_threshold:
                reasons.append(f"deflated_sharpe_ratio_low:{float(deflated_sharpe):.2f}")

        risk_level = self._risk_level(reasons, signals)
        if not reasons:
            reasons.append("未发现明显过拟合信号。")
        return OverfitResult(risk_level=risk_level, reasons=reasons, signals=signals)

    def _sample_decay_signal(self, train_metrics: Mapping[str, Any], test_metrics: Mapping[str, Any], *, metric: str) -> dict[str, Any]:
        train_value = _number(train_metrics.get(metric))
        test_value = _number(test_metrics.get(metric))
        if train_value is None or test_value is None:
            return {"flag": False, "message": f"{metric}_sample_decay_unavailable", "ratio": None}
        if train_value <= 0:
            return {"flag": False, "message": f"{metric}_sample_decay_not_applicable", "ratio": None}
        ratio = float(test_value / train_value)
        flag = ratio < self.decay_threshold
        return {
            "flag": flag,
            "ratio": ratio,
            "message": f"{metric}_sample_decay:{ratio:.2f}" if flag else f"{metric}_sample_decay_ok:{ratio:.2f}",
        }

    def _parameter_gap_signal(self, batch_summary: pd.DataFrame, *, metric: str) -> dict[str, Any]:
        values = pd.to_numeric(batch_summary[metric], errors="coerce").dropna().sort_values(ascending=False)
        if len(values) < 2:
            return {"flag": False, "message": "parameter_gap_unavailable", "gap": None}
        best = float(values.iloc[0])
        second = float(values.iloc[1])
        gap = best - second
        relative_gap = gap / max(abs(second), 1e-12)
        flag = relative_gap > 0.5
        return {
            "flag": flag,
            "gap": gap,
            "relative_gap": relative_gap,
            "message": f"parameter_gap_large:{relative_gap:.2f}" if flag else f"parameter_gap_ok:{relative_gap:.2f}",
        }

    def _risk_level(self, reasons: list[str], signals: dict[str, Any]) -> str:
        flagged = 0
        if "sample_decay" in signals and signals["sample_decay"].get("flag"):
            flagged += 1
        if "parameter_gap" in signals and signals["parameter_gap"].get("flag"):
            flagged += 1
        dsr = signals.get("deflated_sharpe_ratio")
        if dsr is not None and float(dsr) < self.sharpe_warning_threshold:
            flagged += 1
        if flagged >= 2:
            return "high"
        if flagged == 1 or any(reason.startswith("deflated_sharpe_ratio_low") for reason in reasons):
            return "medium"
        return "low"


def _number(value: Any) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)
