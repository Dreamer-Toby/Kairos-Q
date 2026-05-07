from __future__ import annotations

from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from src.analysis.walk_forward import WalkForwardEngine
from src.experiments import BatchRunPayload


class DummyResult:
    strategy_id = "dummy"

    def __init__(self, *, start_date: str, total_return: float) -> None:
        dates = pd.date_range(start_date, periods=4, freq="D")
        self.equity_curve = pd.DataFrame(
            {
                "date": dates,
                "value": [100.0, 100.0 * (1 + total_return / 3), 100.0 * (1 + 2 * total_return / 3), 100.0 * (1 + total_return)],
            }
        )
        self.position_history = pd.DataFrame({"date": [str(dates[0].date())], "symbol": ["AAA"], "size": [1]})
        self.orders = pd.DataFrame({"symbol": ["AAA"], "status": ["completed"]})
        self.trades = pd.DataFrame()
        self.rebalances = pd.DataFrame({"signal_date": [str(dates[0].date())]})
        self.rebalance_plans = pd.DataFrame()


def _base_config() -> dict[str, Any]:
    return {
        "strategy_id": "dummy",
        "symbols": ["AAA"],
        "start_date": "2024-01-01",
        "end_date": "2024-01-20",
        "initial_cash": 100.0,
        "strategy_params": {},
    }


def _runner(calls: list[dict[str, Any]]):
    def run(config: dict[str, Any]) -> BatchRunPayload:
        calls.append(deepcopy(config))
        lookback = int(config.get("strategy_params", {}).get("lookback", 20))
        score = {20: 0.1, 60: 0.3}.get(lookback, 0.05)
        return BatchRunPayload(
            strategy_id="dummy",
            config=config,
            result=DummyResult(start_date=str(config["start_date"]), total_return=score),
            performance_summary={
                "total_return": score,
                "annual_return": score,
                "max_drawdown": -0.05,
                "sharpe": score,
            },
        )

    return run


def test_walk_forward_builds_expected_windows(tmp_path: Path) -> None:
    engine = WalkForwardEngine(run_callable=_runner([]), runs_dir=tmp_path / "runs", batches_dir=tmp_path / "batches")

    windows = engine.build_windows("2024-01-01", "2024-01-20", train_window_days=10, test_window_days=5, step_days=5)

    assert len(windows) == 2
    assert windows[0]["train_start"] == date(2024, 1, 1)
    assert windows[0]["test_end"] == date(2024, 1, 15)
    assert windows[1]["train_start"] == date(2024, 1, 6)


def test_walk_forward_runs_single_window_and_selects_best_params(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    config = _base_config()
    config["end_date"] = "2024-01-12"
    engine = WalkForwardEngine(run_callable=_runner(calls), runs_dir=tmp_path / "runs", batches_dir=tmp_path / "batches")

    result = engine.run(
        base_config=config,
        parameter_grid={"strategy_params.lookback": [20, 60]},
        train_window_days=5,
        test_window_days=4,
        step_days=99,
    )

    assert len(result.window_summary) == 1
    assert result.window_summary.iloc[0]["selected_parameter_set"] == {"strategy_params.lookback": 60}
    assert any(call["start_date"] == "2024-01-06" and call["strategy_params"]["lookback"] == 60 for call in calls)


def test_walk_forward_handles_multiple_windows(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    engine = WalkForwardEngine(run_callable=_runner(calls), runs_dir=tmp_path / "runs", batches_dir=tmp_path / "batches")

    result = engine.run(
        base_config=_base_config(),
        parameter_grid={"strategy_params.lookback": [20, 60]},
        train_window_days=10,
        test_window_days=5,
        step_days=5,
    )

    assert len(result.windows) == 2
    assert result.window_summary["status"].tolist() == ["ok", "ok"]


def test_walk_forward_combines_out_of_sample_equity(tmp_path: Path) -> None:
    engine = WalkForwardEngine(run_callable=_runner([]), runs_dir=tmp_path / "runs", batches_dir=tmp_path / "batches")

    result = engine.run(
        base_config=_base_config(),
        parameter_grid={"strategy_params.lookback": [60]},
        train_window_days=10,
        test_window_days=5,
        step_days=5,
    )

    assert not result.combined_oos_equity_curve.empty
    assert result.combined_oos_metrics["final_value"] > 100.0
    assert "run_score" in result.combined_oos_metrics


def test_walk_forward_progress_callback_reports_completion(tmp_path: Path) -> None:
    updates: list[dict[str, Any]] = []
    engine = WalkForwardEngine(run_callable=_runner([]), runs_dir=tmp_path / "runs", batches_dir=tmp_path / "batches")

    engine.run(
        base_config=_base_config(),
        parameter_grid={"strategy_params.lookback": [60]},
        train_window_days=10,
        test_window_days=5,
        step_days=5,
        progress_callback=updates.append,
    )

    assert updates
    assert updates[-1]["stage"] == "finished"
    assert updates[-1]["completed_windows"] == updates[-1]["total_windows"]
