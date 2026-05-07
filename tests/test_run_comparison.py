from __future__ import annotations

from pathlib import Path

import json
import pandas as pd

from src.analysis import compare_runs


def _write_run(
    base_dir: Path,
    run_id: str,
    *,
    values: list[float] | None = None,
    dates: list[str] | None = None,
    total_return: float = 0.1,
) -> Path:
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "config.json").write_text(
        json.dumps(
            {
                "strategy_id": run_id.split("_", 2)[-1],
                "start_date": "2024-01-01",
                "end_date": "2024-01-05",
                "symbols": ["AAA"],
                "data_provider_id": "csv",
                "benchmark": {"enabled": True, "benchmark_type": "buy_and_hold_symbol"},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "performance_summary.json").write_text(
        json.dumps(
            {
                "total_return": total_return,
                "annual_return": total_return * 10,
                "max_drawdown": -0.1,
                "sharpe": 1.0 + total_return,
                "sortino": 1.5 + total_return,
                "monthly_win_rate": 0.5,
                "profit_factor": 2.0,
            }
        ),
        encoding="utf-8",
    )
    pd.DataFrame({"symbol": ["AAA"], "status": ["completed"], "constraint_status": ["filled"]}).to_csv(
        run_dir / "orders.csv",
        index=False,
    )
    pd.DataFrame({"signal_date": ["2024-01-01"]}).to_csv(run_dir / "rebalances.csv", index=False)
    pd.DataFrame({"date": ["2024-01-05"], "benchmark_return": [0.02], "excess_return": [total_return - 0.02]}).to_csv(
        run_dir / "benchmark.csv",
        index=False,
    )
    if values is not None:
        equity_dates = dates or pd.bdate_range("2024-01-01", periods=len(values)).strftime("%Y-%m-%d").tolist()
        pd.DataFrame({"date": equity_dates, "value": values}).to_csv(
            run_dir / "equity_curve.csv",
            index=False,
        )
    return run_dir


def test_run_comparison_aligns_equity_curves_by_inner_join(tmp_path: Path) -> None:
    _write_run(
        tmp_path,
        "20240101_120000_a",
        dates=["2024-01-01", "2024-01-02", "2024-01-03"],
        values=[100.0, 101.0, 102.0],
    )
    _write_run(
        tmp_path,
        "20240102_120000_b",
        dates=["2024-01-02", "2024-01-03", "2024-01-04"],
        values=[100.0, 99.0, 103.0],
        total_return=0.03,
    )

    result = compare_runs(tmp_path, ["20240101_120000_a", "20240102_120000_b"])

    assert result.comparison_equity_curve["date"].tolist() == ["2024-01-02", "2024-01-03"]
    assert list(result.comparison_equity_curve.columns) == ["date", "20240101_120000_a", "20240102_120000_b"]
    assert not result.comparison_drawdown.empty


def test_run_comparison_metrics_include_core_stats_and_counts(tmp_path: Path) -> None:
    _write_run(tmp_path, "20240101_120000_a", values=[100.0, 110.0], total_return=0.1)
    _write_run(tmp_path, "20240102_120000_b", values=[100.0, 105.0], total_return=0.05)

    result = compare_runs(tmp_path, ["20240101_120000_a", "20240102_120000_b"])

    assert len(result.comparison_metrics) == 2
    assert {"total_return", "max_drawdown", "sharpe", "sortino", "monthly_win_rate", "profit_factor", "order_count", "rebalance_count"}.issubset(
        result.comparison_metrics.columns
    )
    assert result.comparison_metrics.loc[0, "total_return"] == 0.1
    assert not result.ranking.empty


def test_run_comparison_skips_missing_equity_curve_with_warning(tmp_path: Path) -> None:
    _write_run(tmp_path, "20240101_120000_a", values=[100.0, 110.0])
    _write_run(tmp_path, "20240102_120000_b", values=None)

    result = compare_runs(tmp_path, ["20240101_120000_a", "20240102_120000_b"])

    assert "20240102_120000_b: missing_equity_curve.csv" in result.warnings
    assert list(result.comparison_equity_curve.columns) == ["date", "20240101_120000_a"]


def test_run_comparison_outputs_are_csv_safe(tmp_path: Path) -> None:
    _write_run(tmp_path, "20240101_120000_a", values=[100.0, 110.0])

    result = compare_runs(tmp_path, ["20240101_120000_a"])

    assert "run_id" in result.comparison_metrics.to_csv(index=False)
    assert "date" in result.comparison_equity_curve.to_csv(index=False)
