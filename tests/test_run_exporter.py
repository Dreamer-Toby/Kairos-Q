from __future__ import annotations

from pathlib import Path

import json
import pandas as pd

from src.analysis import export_backtest_run


class DummyResult:
    strategy_id = "dummy"
    equity_curve = pd.DataFrame({"date": ["2024-01-01"], "value": [100.0]})
    position_history = pd.DataFrame({"date": ["2024-01-01"], "symbol": ["AAA"], "meta": [{"a": 1}]})
    orders = pd.DataFrame({"symbol": ["AAA"], "detail": [[{"x": 1}]]})
    trades = pd.DataFrame({"symbol": ["AAA"], "pnl_comm": [10.0]})
    rebalances = pd.DataFrame({"signal_date": ["2024-01-01"]})
    rebalance_plans = pd.DataFrame()


def test_export_backtest_run_writes_artifacts_and_serializes_nested_fields(tmp_path: Path) -> None:
    run_dir = export_backtest_run(
        base_dir=tmp_path,
        strategy_id="dummy",
        config={"strategy_params": {"lookback": 3}},
        result=DummyResult(),
        performance_summary={"total_return": 0.1},
        benchmark=pd.DataFrame({"date": ["2024-01-01"], "benchmark_value": [100.0]}),
        rebalance_audit=pd.DataFrame({"risk_adjustments": [[{"rule": "x"}]]}),
        data_quality=pd.DataFrame({"symbol": ["AAA"], "warnings": [["volume_all_zero"]]}),
    )

    expected = {
        "config.json",
        "equity_curve.csv",
        "position_history.csv",
        "orders.csv",
        "trades.csv",
        "rebalances.csv",
        "rebalance_plans.csv",
        "rebalance_audit.csv",
        "performance_summary.json",
        "benchmark.csv",
        "data_quality.csv",
    }
    assert expected.issubset({path.name for path in run_dir.iterdir()})
    assert json.loads((run_dir / "config.json").read_text(encoding="utf-8"))["strategy_params"]["lookback"] == 3
    assert "a" in (run_dir / "position_history.csv").read_text(encoding="utf-8-sig")
    performance = json.loads((run_dir / "performance_summary.json").read_text(encoding="utf-8"))
    assert performance["successful_trade_count"] == 1
