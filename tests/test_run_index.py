from __future__ import annotations

from pathlib import Path

import json
import pandas as pd

from src.analysis import build_run_index


def _write_run(
    base_dir: Path,
    run_id: str,
    *,
    strategy_id: str = "monthly_momentum",
    total_return: float = 0.1,
    orders: pd.DataFrame | None = None,
    rebalances: pd.DataFrame | None = None,
    benchmark: pd.DataFrame | None = None,
) -> Path:
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "config.json").write_text(
        json.dumps(
            {
                "strategy_id": strategy_id,
                "start_date": "2024-01-01",
                "end_date": "2024-03-31",
                "symbols": ["AAA", "BBB"],
                "data_provider_id": "csv",
                "benchmark": {"enabled": benchmark is not None, "benchmark_type": "buy_and_hold_symbol"},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "performance_summary.json").write_text(
        json.dumps(
            {
                "total_return": total_return,
                "annual_return": total_return * 2,
                "max_drawdown": -0.05,
                "sharpe": 1.2,
            }
        ),
        encoding="utf-8",
    )
    (orders if orders is not None else pd.DataFrame()).to_csv(run_dir / "orders.csv", index=False)
    (rebalances if rebalances is not None else pd.DataFrame()).to_csv(run_dir / "rebalances.csv", index=False)
    if benchmark is not None:
        benchmark.to_csv(run_dir / "benchmark.csv", index=False)
    return run_dir


def test_run_index_scans_complete_runs_and_counts_records(tmp_path: Path) -> None:
    orders = pd.DataFrame(
        {
            "symbol": ["AAA", "BBB", "CCC"],
            "status": ["completed", "rejected", "completed"],
            "reject_reason": ["", "limit_up_buy_blocked", ""],
            "constraint_status": ["filled", "rejected", "partially_filled"],
        }
    )
    rebalances = pd.DataFrame({"signal_date": ["2024-01-02", "2024-02-01"]})
    benchmark = pd.DataFrame({"date": ["2024-01-01"], "benchmark_return": [0.08], "excess_return": [0.02]})
    _write_run(tmp_path, "20240101_120000_monthly_momentum", orders=orders, rebalances=rebalances, benchmark=benchmark)
    _write_run(tmp_path, "20240102_120000_buy_and_hold", strategy_id="buy_and_hold", total_return=0.05)

    result = build_run_index(tmp_path)

    assert len(result.index) == 2
    first = result.index[result.index["run_id"] == "20240101_120000_monthly_momentum"].iloc[0]
    assert first["status"] == "ok"
    assert first["strategy_id"] == "monthly_momentum"
    assert first["total_return"] == 0.1
    assert first["order_count"] == 3
    assert first["rebalance_count"] == 2
    assert first["rejected_order_count"] == 1
    assert first["partially_filled_order_count"] == 1
    assert first["benchmark_total_return"] == 0.08


def test_run_index_handles_missing_optional_files(tmp_path: Path) -> None:
    run_dir = _write_run(tmp_path, "20240101_120000_monthly_momentum")
    (run_dir / "orders.csv").unlink()

    result = build_run_index(tmp_path)

    row = result.index.iloc[0]
    assert row["status"] == "incomplete"
    assert "missing_orders.csv" in row["warnings"]


def test_run_index_marks_broken_json_as_error_without_blocking_other_runs(tmp_path: Path) -> None:
    _write_run(tmp_path, "20240101_120000_ok")
    broken = tmp_path / "20240102_120000_broken"
    broken.mkdir()
    (broken / "config.json").write_text("{bad-json", encoding="utf-8")

    result = build_run_index(tmp_path)

    assert set(result.index["status"]) == {"ok", "error"}
    broken_row = result.index[result.index["run_id"] == "20240102_120000_broken"].iloc[0]
    assert "invalid_config.json" in broken_row["warnings"][0]


def test_run_index_can_be_serialized_to_csv(tmp_path: Path) -> None:
    _write_run(tmp_path, "20240101_120000_monthly_momentum")
    result = build_run_index(tmp_path)

    csv_text = result.index.to_csv(index=False)

    assert "run_id" in csv_text
