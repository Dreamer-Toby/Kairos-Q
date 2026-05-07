from __future__ import annotations

from pathlib import Path

import json
import pandas as pd

from src.analysis import build_run_report, export_run_report_markdown
from tests.run_fake_helpers import write_fake_run


def test_complete_run_report_contains_all_core_sections(tmp_path: Path) -> None:
    write_fake_run(
        tmp_path,
        "20240101_120000_report",
        total_return=0.12,
        strategy_excess_return=0.08,
        metadata={"title": "Report Run", "tags": ["baseline"], "favorite": True},
        include_report_artifacts=True,
    )
    write_fake_run(tmp_path, "20240102_120000_better", total_return=0.2, annual_return=0.3, sharpe=1.5)

    report = build_run_report(tmp_path, "20240101_120000_report")

    assert report.run_id == "20240101_120000_report"
    assert report.metadata["title"] == "Report Run"
    assert "total_return" in report.performance_summary
    assert report.benchmark_summary["enabled"] is True
    assert report.execution_summary["order_count"] == 3
    assert report.risk_summary["risk_adjustment_rebalance_count"] == 1
    assert report.market_constraint_summary["limit_up_buy_reject_count"] == 1
    assert report.data_quality_summary["available"] is True
    assert report.best_run_summary["available"] is True
    assert report.key_findings


def test_run_report_tolerates_missing_artifacts(tmp_path: Path) -> None:
    run_dir = write_fake_run(tmp_path, "20240101_120000_missing")
    (run_dir / "benchmark.csv").unlink()
    (run_dir / "data_quality.csv").unlink(missing_ok=True)
    (run_dir / "rebalance_audit.csv").unlink(missing_ok=True)

    report = build_run_report(tmp_path, "20240101_120000_missing")

    assert report.run_id == "20240101_120000_missing"
    assert any("missing_benchmark.csv" in warning for warning in report.warnings)
    assert any("missing_data_quality.csv" in warning for warning in report.warnings)
    assert report.performance_summary["equity_rows"] == 2


def test_run_report_tolerates_broken_config_json(tmp_path: Path) -> None:
    run_dir = write_fake_run(tmp_path, "20240101_120000_broken", include_report_artifacts=True)
    (run_dir / "config.json").write_text("{bad-json", encoding="utf-8")

    report = build_run_report(tmp_path, "20240101_120000_broken")

    assert any("invalid_config.json" in warning for warning in report.warnings)
    assert report.execution_summary["order_count"] == 3
    assert report.performance_summary["equity_rows"] == 2


def test_run_report_markdown_export_handles_missing_fields(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_markdown")
    report = build_run_report(tmp_path, "20240101_120000_markdown")

    markdown = export_run_report_markdown(report)

    assert "# Run Report" in markdown
    assert "## Key Findings" in markdown
    assert "## 绩效摘要" in markdown
    assert "missing_data_quality.csv" in markdown


def test_run_report_key_findings_are_based_on_real_records(tmp_path: Path) -> None:
    write_fake_run(
        tmp_path,
        "20240101_120000_findings",
        total_return=0.12,
        strategy_excess_return=0.08,
        include_report_artifacts=True,
    )

    report = build_run_report(tmp_path, "20240101_120000_findings")
    text = "\n".join(report.key_findings)

    assert "跑赢 benchmark" in text
    assert "订单被拒绝" in text
    assert "风险层调整" in text
    assert "数据质量检查发现" in text


def test_run_report_best_run_summary_integrates_run_index(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_current", annual_return=0.1, max_drawdown=-0.05, sharpe=1.0)
    write_fake_run(tmp_path, "20240102_120000_best", annual_return=0.3, max_drawdown=-0.04, sharpe=1.5)

    report = build_run_report(tmp_path, "20240101_120000_current")

    assert report.best_run_summary["best_run_id"] == "20240102_120000_best"
    assert report.best_run_summary["current_rank"] == 2


def test_run_report_reads_monte_carlo_artifacts(tmp_path: Path) -> None:
    run_dir = write_fake_run(tmp_path, "20240101_120000_mc")
    (run_dir / "monte_carlo_summary.json").write_text(
        json.dumps(
            {
                "summary": {
                    "return_mean": 0.1,
                    "return_median": 0.09,
                    "realized_return_percentile": 0.75,
                },
                "confidence_band": [
                    {"step": 0, "lower": 100.0, "median": 100.0, "upper": 100.0},
                    {"step": 1, "lower": 101.0, "median": 102.0, "upper": 103.0},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    report = build_run_report(tmp_path, "20240101_120000_mc")

    assert report.monte_carlo_summary["realized_return_percentile"] == 0.75
    assert "monte_carlo_confidence_band" in report.chart_data
    markdown = export_run_report_markdown(report)
    assert "Monte Carlo 分析" in markdown
