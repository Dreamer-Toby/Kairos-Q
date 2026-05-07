from __future__ import annotations

from pathlib import Path

import json
import pandas as pd


def write_fake_run(
    base_dir: Path,
    run_id: str,
    *,
    strategy_id: str = "monthly_momentum",
    symbols: list[str] | None = None,
    total_return: float = 0.1,
    annual_return: float = 0.2,
    max_drawdown: float = -0.05,
    sharpe: float = 1.0,
    benchmark_type: str = "buy_and_hold_symbol",
    strategy_excess_return: float = 0.02,
    metadata: dict | None = None,
    config_extra: dict | None = None,
    include_report_artifacts: bool = False,
) -> Path:
    run_dir = base_dir / run_id
    run_dir.mkdir(parents=True)
    config = {
        "strategy_id": strategy_id,
        "start_date": "2024-01-01",
        "end_date": "2024-03-31",
        "symbols": symbols or ["AAA", "BBB"],
        "data_provider_id": "csv",
        "strategy_params": {"lookback": 60, "top_n": 1},
        "benchmark": {"enabled": True, "benchmark_type": benchmark_type},
    }
    if config_extra:
        config.update(config_extra)
    (run_dir / "config.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
    (run_dir / "performance_summary.json").write_text(
        json.dumps(
            {
                "total_return": total_return,
                "annual_return": annual_return,
                "max_drawdown": max_drawdown,
                "sharpe": sharpe,
            }
        ),
        encoding="utf-8",
    )
    pd.DataFrame({"symbol": ["AAA"], "status": ["completed"], "constraint_status": ["filled"]}).to_csv(
        run_dir / "orders.csv",
        index=False,
    )
    pd.DataFrame({"signal_date": ["2024-01-02"]}).to_csv(run_dir / "rebalances.csv", index=False)
    pd.DataFrame(
        {
            "date": ["2024-01-01", "2024-01-02"],
            "benchmark_return": [0.0, total_return - strategy_excess_return],
            "excess_return": [0.0, strategy_excess_return],
        }
    ).to_csv(run_dir / "benchmark.csv", index=False)
    pd.DataFrame({"date": ["2024-01-01", "2024-01-02"], "value": [100.0, 100.0 * (1.0 + total_return)]}).to_csv(
        run_dir / "equity_curve.csv",
        index=False,
    )
    if metadata is not None:
        payload = {"run_id": run_id, **metadata}
        (run_dir / "metadata.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    if include_report_artifacts:
        pd.DataFrame(
            {
                "rebalance_id": ["RB0001"],
                "signal_date": ["2024-01-02"],
                "raw_target_weights": [json.dumps({"AAA": 1.0})],
                "constrained_target_weights": [json.dumps({"AAA": 0.5})],
                "risk_adjustments": [
                    json.dumps(
                        [
                            {
                                "symbol": "AAA",
                                "rule_name": "max_position_weight",
                                "raw_weight": 1.0,
                                "constrained_weight": 0.5,
                            }
                        ]
                    )
                ],
                "risk_rules_applied": [json.dumps(["max_position_weight"])],
                "rejected_orders": [json.dumps([{"symbol": "BBB", "reject_reason": "limit_up_buy_blocked"}])],
                "partially_filled_orders": [json.dumps([{"symbol": "AAA", "constraint_status": "partially_filled"}])],
                "target_weight_gap": [json.dumps({"AAA": {"target_weight": 0.5, "final_weight": 0.3, "weight_gap": 0.2}})],
                "main_reason_for_gap": ["limit_up_buy_blocked"],
                "human_readable_summary": ["风险层限仓，且 BBB 买入因涨停被拒绝。"],
                "audit_status": ["warning"],
            }
        ).to_csv(run_dir / "rebalance_audit.csv", index=False)
        pd.DataFrame({"signal_date": ["2024-01-02"], "execution_stage": ["sell_phase"]}).to_csv(
            run_dir / "rebalance_plans.csv",
            index=False,
        )
        pd.DataFrame(
            {
                "symbol": ["AAA", "BBB"],
                "status": ["warning", "ok"],
                "warnings": [json.dumps(["volume_all_zero"]), json.dumps([])],
                "errors": [json.dumps([]), json.dumps([])],
                "start_date": ["2024-01-01", "2024-01-01"],
                "end_date": ["2024-01-02", "2024-01-02"],
                "row_count": [2, 2],
            }
        ).to_csv(run_dir / "data_quality.csv", index=False)
        pd.DataFrame(
            {
                "symbol": ["AAA", "BBB", "CCC"],
                "status": ["completed", "rejected", "completed"],
                "size": [100, 0, 50],
                "value": [1000.0, 0.0, 500.0],
                "commission": [1.0, 0.0, 0.5],
                "reject_reason": ["", "limit_up_buy_blocked", ""],
                "constraint_status": ["filled", "rejected", "partially_filled"],
                "slippage_bps": [10, 10, 10],
            }
        ).to_csv(run_dir / "orders.csv", index=False)
    return run_dir
