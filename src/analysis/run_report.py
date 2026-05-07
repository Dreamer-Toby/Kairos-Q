from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import ast
import json

import pandas as pd

from src.analysis.attribution import brinson_attribution
from src.analysis.best_run import compare_current_to_best
from src.analysis.capacity import estimate_strategy_capacity
from src.analysis.run_index import build_run_index
from src.analysis.run_metadata import load_run_metadata
from src.analysis.statistical_tests import strategy_significance_test
from src.analysis.tca import analyze_tca
from src.analysis.trade_stats import calculate_trade_stats


@dataclass
class RunReport:
    run_id: str
    metadata: dict[str, Any]
    config_summary: dict[str, Any]
    performance_summary: dict[str, Any]
    benchmark_summary: dict[str, Any]
    execution_summary: dict[str, Any]
    risk_summary: dict[str, Any]
    market_constraint_summary: dict[str, Any]
    rebalance_summary: dict[str, Any]
    data_quality_summary: dict[str, Any]
    best_run_summary: dict[str, Any]
    attribution_summary: dict[str, Any]
    statistical_test_summary: dict[str, Any]
    capacity_summary: dict[str, Any]
    tca_summary: dict[str, Any]
    version_info: dict[str, Any]
    key_findings: list[str]
    monte_carlo_summary: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)
    chart_data: dict[str, pd.DataFrame] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "metadata": self.metadata,
            "config_summary": self.config_summary,
            "performance_summary": self.performance_summary,
            "benchmark_summary": self.benchmark_summary,
            "execution_summary": self.execution_summary,
            "risk_summary": self.risk_summary,
            "market_constraint_summary": self.market_constraint_summary,
            "rebalance_summary": self.rebalance_summary,
            "data_quality_summary": self.data_quality_summary,
            "best_run_summary": self.best_run_summary,
            "attribution_summary": self.attribution_summary,
            "statistical_test_summary": self.statistical_test_summary,
            "capacity_summary": self.capacity_summary,
            "tca_summary": self.tca_summary,
            "version_info": self.version_info,
            "key_findings": self.key_findings,
            "monte_carlo_summary": self.monte_carlo_summary,
            "warnings": self.warnings,
            "tables": {name: frame.to_dict(orient="records") for name, frame in self.tables.items()},
            "chart_data": {name: frame.to_dict(orient="records") for name, frame in self.chart_data.items()},
        }


class RunReportBuilder:
    """Build a single-run report from exported run artifacts."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir)

    def build(self, run_id: str, *, best_metric: str = "run_score") -> RunReport:
        run_dir = self.base_dir / run_id
        warnings: list[str] = []
        metadata = load_run_metadata(run_dir)
        warnings.extend(metadata.warnings)

        config = _read_json(run_dir / "config.json", warnings)
        performance = _read_json(run_dir / "performance_summary.json", warnings)
        equity = _read_csv(run_dir / "equity_curve.csv", warnings)
        position_history = _read_csv(run_dir / "position_history.csv", warnings, optional=True)
        benchmark = _read_csv(run_dir / "benchmark.csv", warnings, optional=True)
        orders = _read_csv(run_dir / "orders.csv", warnings)
        trades = _read_csv(run_dir / "trades.csv", warnings, optional=True)
        rebalances = _read_csv(run_dir / "rebalances.csv", warnings)
        plans = _read_csv(run_dir / "rebalance_plans.csv", warnings, optional=True)
        audit = _read_csv(run_dir / "rebalance_audit.csv", warnings, optional=True)
        data_quality = _read_csv(run_dir / "data_quality.csv", warnings, optional=True)
        monte_carlo_payload = _read_optional_json(run_dir / "monte_carlo_summary.json", warnings)
        version_info = _read_optional_json(run_dir / "version_info.json", warnings)
        monte_carlo_summary = _monte_carlo_summary(monte_carlo_payload)
        monte_carlo_tables = _monte_carlo_tables(monte_carlo_payload)
        warnings.extend(_warnings_from_config(config))

        config_summary = _config_summary(config)
        performance_summary = _performance_summary(performance, equity, orders, trades)
        benchmark_summary = _benchmark_summary(config_summary, benchmark)
        execution_summary = _execution_summary(orders, rebalances)
        risk_summary = _risk_summary(audit, rebalances)
        market_summary = _market_constraint_summary(orders, audit)
        rebalance_summary = _rebalance_summary(audit)
        data_quality_summary = _data_quality_summary(data_quality, warnings)
        best_summary = _best_run_summary(self.base_dir, run_id, best_metric, warnings)
        attribution_summary, attribution_tables = _attribution_summary(position_history, benchmark)
        statistical_summary = _statistical_test_summary(equity, benchmark)
        capacity_result = estimate_strategy_capacity(orders, {})
        capacity_summary = capacity_result.to_dict()
        tca_result = analyze_tca(orders)
        tca_summary = tca_result.summary
        key_findings = _key_findings(
            benchmark_summary=benchmark_summary,
            performance_summary=performance_summary,
            execution_summary=execution_summary,
            risk_summary=risk_summary,
            data_quality_summary=data_quality_summary,
            best_run_summary=best_summary,
            monte_carlo_summary=monte_carlo_summary,
            attribution_summary=attribution_summary,
            statistical_test_summary=statistical_summary,
            capacity_summary=capacity_summary,
            tca_summary=tca_summary,
            warnings=warnings,
        )
        chart_data = _chart_data(equity, benchmark)
        confidence_band = monte_carlo_tables.get("monte_carlo_confidence_band", pd.DataFrame())
        if not confidence_band.empty:
            chart_data["monte_carlo_confidence_band"] = confidence_band
        tables = {
            "recent_rebalances": _recent_rebalances(audit),
            "notable_rebalances": _notable_rebalances(audit),
            "data_quality": data_quality,
            "orders": orders,
            "trades": trades,
            "rebalance_audit": audit,
            "rebalance_plans": plans,
            "position_history": position_history,
        }
        tables.update(monte_carlo_tables)
        tables.update(attribution_tables)
        tables["tca_order_costs"] = tca_result.order_costs
        tables["tca_by_symbol"] = tca_result.by_symbol
        tables["tca_by_direction"] = tca_result.by_direction

        return RunReport(
            run_id=run_id,
            metadata=metadata.metadata.to_dict(),
            config_summary=config_summary,
            performance_summary=performance_summary,
            benchmark_summary=benchmark_summary,
            execution_summary=execution_summary,
            risk_summary=risk_summary,
            market_constraint_summary=market_summary,
            rebalance_summary=rebalance_summary,
            data_quality_summary=data_quality_summary,
            best_run_summary=best_summary,
            attribution_summary=attribution_summary,
            statistical_test_summary=statistical_summary,
            capacity_summary=capacity_summary,
            tca_summary=tca_summary,
            version_info=version_info,
            key_findings=key_findings,
            monte_carlo_summary=monte_carlo_summary,
            warnings=warnings,
            tables=tables,
            chart_data=chart_data,
        )


def build_run_report(base_dir: Path | str, run_id: str, *, best_metric: str = "run_score") -> RunReport:
    return RunReportBuilder(base_dir).build(run_id, best_metric=best_metric)


def export_run_report_markdown(report: RunReport, path: Path | str | None = None) -> str:
    lines = [
        f"# Run Report: {report.metadata.get('title') or report.run_id}",
        "",
        "## Run 基本信息",
        _markdown_dict(report.metadata),
        "",
        "## Key Findings",
        _markdown_list(report.key_findings),
        "",
        "## 配置摘要",
        _markdown_dict(report.config_summary),
        "",
        "## 绩效摘要",
        _markdown_dict(report.performance_summary),
        "",
        "## Monte Carlo 分析",
        _markdown_dict(report.monte_carlo_summary) if report.monte_carlo_summary else "未生成",
        "",
        "## Benchmark 摘要",
        _markdown_dict(report.benchmark_summary),
        "",
        "## 收益归因",
        _markdown_dict(report.attribution_summary),
        "",
        "## 统计检验",
        _markdown_dict(report.statistical_test_summary),
        "",
        "## 容量分析",
        _markdown_dict(report.capacity_summary),
        "",
        "## TCA / 交易成本分析",
        _markdown_dict(report.tca_summary),
        "",
        "## 版本信息",
        _markdown_dict(report.version_info),
        "",
        "## 交易与执行摘要",
        _markdown_dict(report.execution_summary),
        "",
        "## 风险约束摘要",
        _markdown_dict(report.risk_summary),
        "",
        "## 市场约束摘要",
        _markdown_dict(report.market_constraint_summary),
        "",
        "## 调仓复盘摘要",
        _markdown_dict(report.rebalance_summary),
        "",
        "## 数据质量摘要",
        _markdown_dict(report.data_quality_summary),
        "",
        "## Current vs Best Run",
        _markdown_dict(report.best_run_summary),
        "",
        "## Warnings / 当前限制",
        _markdown_list(report.warnings or ["无"]),
        "",
    ]
    markdown = "\n".join(lines)
    if path is not None:
        Path(path).write_text(markdown, encoding="utf-8")
    return markdown


def _read_json(path: Path, warnings: list[str]) -> dict[str, Any]:
    if not path.exists():
        warnings.append(f"missing_{path.name}")
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"invalid_{path.name}:{exc}")
        return {}
    if not isinstance(payload, dict):
        warnings.append(f"invalid_{path.name}:not_an_object")
        return {}
    return payload


def _read_optional_json(path: Path, warnings: list[str]) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"invalid_{path.name}:{exc}")
        return {}
    if not isinstance(payload, dict):
        warnings.append(f"invalid_{path.name}:not_an_object")
        return {}
    return payload


def _read_csv(path: Path, warnings: list[str], *, optional: bool = False) -> pd.DataFrame:
    if not path.exists():
        warnings.append(f"missing_{path.name}")
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"invalid_{path.name}:{exc}")
        return pd.DataFrame()


def _config_summary(config: dict[str, Any]) -> dict[str, Any]:
    benchmark = _as_dict(config.get("benchmark"))
    universe_config = _as_dict(config.get("universe_config"))
    return {
        "strategy_id": config.get("strategy_id"),
        "strategy_params": config.get("strategy_params", {}),
        "start_date": config.get("start_date"),
        "end_date": config.get("end_date"),
        "symbols": config.get("symbols"),
        "initial_cash": config.get("initial_cash"),
        "commission": config.get("commission"),
        "data_provider": config.get("data_provider_id") or config.get("data_provider"),
        "backtest_engine": config.get("backtest_engine_id"),
        "market_rule": config.get("market_rule", {}),
        "cash_policy": config.get("cash_policy", {}),
        "risk_constraints": config.get("portfolio_constraints", {}),
        "benchmark_config": benchmark,
        "benchmark_type": benchmark.get("benchmark_type", "none"),
        "universe_mode": config.get("universe_mode", "manual"),
        "universe_config": universe_config,
        "universe_warnings": _string_list(config.get("universe_warnings")),
        "corporate_action_warnings": _string_list(config.get("corporate_action_warnings")),
    }


def _performance_summary(performance: dict[str, Any], equity: pd.DataFrame, orders: pd.DataFrame, trades: pd.DataFrame) -> dict[str, Any]:
    summary = dict(performance)
    for key, value in calculate_trade_stats(orders, trades).items():
        summary.setdefault(key, value)
    if not equity.empty and {"date", "value"}.issubset(equity.columns):
        values = pd.to_numeric(equity["value"], errors="coerce").dropna()
        summary["equity_start_date"] = str(equity["date"].iloc[0])
        summary["equity_end_date"] = str(equity["date"].iloc[-1])
        summary["equity_rows"] = int(len(equity))
        if not values.empty:
            summary.setdefault("final_value", float(values.iloc[-1]))
    else:
        summary["equity_rows"] = 0
    return summary


def _benchmark_summary(config_summary: dict[str, Any], benchmark: pd.DataFrame) -> dict[str, Any]:
    benchmark_type = config_summary.get("benchmark_type") or "none"
    if benchmark.empty:
        return {"enabled": False, "benchmark_type": benchmark_type, "message": "未启用 benchmark 或缺少 benchmark.csv"}
    last = benchmark.iloc[-1]
    return {
        "enabled": True,
        "benchmark_type": benchmark_type,
        "benchmark_total_return": _number(last.get("benchmark_return")),
        "benchmark_annual_return": _estimate_annual_return(benchmark.get("benchmark_value")),
        "benchmark_max_drawdown": _max_drawdown(benchmark.get("benchmark_value")),
        "strategy_excess_return": _number(last.get("excess_return")),
        "strategy_vs_benchmark_final_ratio": _safe_ratio(last.get("strategy_value"), last.get("benchmark_value")),
        "rows": int(len(benchmark)),
    }


def _attribution_summary(position_history: pd.DataFrame, benchmark: pd.DataFrame) -> tuple[dict[str, Any], dict[str, pd.DataFrame]]:
    if position_history.empty or not {"date", "symbol", "weight", "close"}.issubset(position_history.columns):
        return {"available": False, "message": "缺少 position_history 权重或 close 字段"}, {}
    weights = position_history.pivot_table(index="date", columns="symbol", values="weight", aggfunc="last").fillna(0.0)
    close = position_history.pivot_table(index="date", columns="symbol", values="close", aggfunc="last")
    returns = close.apply(pd.to_numeric, errors="coerce").pct_change().dropna(how="all")
    weights = weights.shift(1).reindex(returns.index).fillna(0.0)
    if returns.empty or weights.empty:
        return {"available": False, "message": "position_history 不足以计算归因"}, {}
    benchmark_weights = pd.DataFrame(1.0 / max(len(weights.columns), 1), index=weights.index, columns=weights.columns)
    result = brinson_attribution(weights, benchmark_weights, returns)
    summary = result.to_dict()
    summary["available"] = not result.detail.empty
    summary["benchmark_available"] = not benchmark.empty
    tables = {"attribution_detail": result.detail} if not result.detail.empty else {}
    return summary, tables


def _statistical_test_summary(equity: pd.DataFrame, benchmark: pd.DataFrame) -> dict[str, Any]:
    if equity.empty or "value" not in equity.columns:
        return {"available": False, "message": "缺少 equity_curve"}
    strategy_returns = pd.to_numeric(equity["value"], errors="coerce").pct_change().dropna()
    benchmark_returns = None
    if not benchmark.empty and "benchmark_value" in benchmark.columns:
        benchmark_returns = pd.to_numeric(benchmark["benchmark_value"], errors="coerce").pct_change().dropna()
    result = strategy_significance_test(strategy_returns, benchmark_returns)
    payload = result.to_dict()
    payload["available"] = result.sample_size >= 2
    return payload


def _execution_summary(orders: pd.DataFrame, rebalances: pd.DataFrame) -> dict[str, Any]:
    order_count = len(orders)
    sizes = pd.to_numeric(orders.get("size", pd.Series(dtype=float)), errors="coerce").fillna(0.0)
    buy_order_count = int((sizes > 0).sum())
    sell_order_count = int((sizes < 0).sum())
    rejected = _rejected_mask(orders)
    partial = _partial_mask(orders)
    total_commission = float(pd.to_numeric(orders.get("commission", pd.Series(dtype=float)), errors="coerce").fillna(0.0).sum())
    total_stamp_tax = float(pd.to_numeric(orders.get("stamp_tax", pd.Series(dtype=float)), errors="coerce").fillna(0.0).sum())
    total_transfer_fee = float(pd.to_numeric(orders.get("transfer_fee", pd.Series(dtype=float)), errors="coerce").fillna(0.0).sum())
    total_fee = float(pd.to_numeric(orders.get("total_fee", pd.Series(dtype=float)), errors="coerce").fillna(0.0).sum())
    if total_fee == 0.0:
        total_fee = total_commission + total_stamp_tax + total_transfer_fee
    values = pd.to_numeric(orders.get("value", pd.Series(dtype=float)), errors="coerce").fillna(0.0)
    rebalance_count = len(rebalances)
    reasons = _value_counts(orders.get("reject_reason")) if "reject_reason" in orders.columns else {}
    asset_types = orders.get("asset_type", pd.Series(dtype=object)).fillna("").astype(str) if not orders.empty else pd.Series(dtype=str)
    fee_by_asset_type: dict[str, float] = {}
    if not orders.empty and not asset_types.empty:
        fee_by_asset_type = (
            pd.DataFrame({"asset_type": asset_types, "total_fee": pd.to_numeric(orders.get("total_fee", pd.Series(dtype=float)), errors="coerce").fillna(0.0)})
            .groupby("asset_type")["total_fee"]
            .sum()
            .to_dict()
        )
    return {
        "order_count": order_count,
        "buy_order_count": buy_order_count,
        "sell_order_count": sell_order_count,
        "rejected_order_count": int(rejected.sum()),
        "partially_filled_order_count": int(partial.sum()),
        "total_commission": total_commission,
        "total_stamp_tax": total_stamp_tax,
        "total_transfer_fee": total_transfer_fee,
        "total_fee": total_fee,
        "total_buy_value": float(values[sizes > 0].sum()),
        "total_sell_value": float(abs(values[sizes < 0].sum())),
        "rebalance_count": rebalance_count,
        "avg_orders_per_rebalance": float(order_count / rebalance_count) if rebalance_count else 0.0,
        "most_common_reject_reasons": reasons,
        "most_common_gap_reasons": {},
        "asset_type_distribution": _value_counts(asset_types) if not asset_types.empty else {},
        "fee_by_asset_type": {str(key): float(value) for key, value in fee_by_asset_type.items() if str(key)},
    }


def _risk_summary(audit: pd.DataFrame, rebalances: pd.DataFrame) -> dict[str, Any]:
    source = audit if not audit.empty else rebalances
    if source.empty:
        return {"risk_adjustment_rebalance_count": 0, "message": "缺少风险调整记录"}
    rules: list[str] = []
    symbols: list[str] = []
    adjusted_count = 0
    target_diff_count = 0
    for _, row in source.iterrows():
        adjustments = _parse_nested(row.get("risk_adjustments"))
        row_rules = _parse_nested(row.get("risk_rules_applied"))
        raw = _parse_nested(row.get("raw_target_weights"))
        constrained = _parse_nested(row.get("constrained_target_weights"))
        if adjustments:
            adjusted_count += 1
            if isinstance(adjustments, list):
                for item in adjustments:
                    if isinstance(item, dict):
                        if item.get("rule_name") or item.get("rule"):
                            rules.append(str(item.get("rule_name") or item.get("rule")))
                        if item.get("symbol"):
                            symbols.append(str(item.get("symbol")))
        if isinstance(row_rules, list):
            rules.extend(str(item) for item in row_rules if item)
        if isinstance(raw, dict) and isinstance(constrained, dict) and _dict_differs(raw, constrained):
            target_diff_count += 1
    return {
        "risk_adjustment_rebalance_count": adjusted_count,
        "most_common_risk_rules": _counts(rules),
        "most_adjusted_symbols": _counts(symbols),
        "target_weight_diff_count": target_diff_count,
        "message": "无风险层调整" if adjusted_count == 0 and target_diff_count == 0 else "风险层曾调整目标权重",
    }


def _market_constraint_summary(orders: pd.DataFrame, audit: pd.DataFrame) -> dict[str, Any]:
    reasons = orders.get("reject_reason", pd.Series(dtype=object)).fillna("").astype(str) if not orders.empty else pd.Series(dtype=str)
    partial = _partial_mask(orders)
    slippage = pd.to_numeric(orders.get("slippage_bps", pd.Series(dtype=float)), errors="coerce") if not orders.empty else pd.Series(dtype=float)
    rejected_total = int(_rejected_mask(orders).sum())
    return {
        "suspended_reject_count": int((reasons == "suspended_or_not_tradable").sum()),
        "limit_up_buy_reject_count": int((reasons == "limit_up_buy_blocked").sum()),
        "limit_down_sell_reject_count": int((reasons == "limit_down_sell_blocked").sum()),
        "volume_partial_fill_count": int(partial.sum()),
        "cash_reject_count": int(reasons.str.contains("cash", case=False, na=False).sum()) if not reasons.empty else 0,
        "lot_size_reject_count": int((reasons == "below_lot_size").sum()) if not reasons.empty else 0,
        "max_slippage_bps": _number(slippage.max()) if not slippage.empty else None,
        "reject_reason_counts": _value_counts(reasons),
        "constraint_impacted": bool(rejected_total or int(partial.sum())),
    }


def _rebalance_summary(audit: pd.DataFrame) -> dict[str, Any]:
    if audit.empty:
        return {"rebalance_audit_rows": 0, "message": "缺少 rebalance_audit.csv"}
    rejected_counts = audit.apply(lambda row: len(_parse_nested(row.get("rejected_orders")) or []), axis=1)
    partial_counts = audit.apply(lambda row: len(_parse_nested(row.get("partially_filled_orders")) or []), axis=1)
    gap_sizes = audit.apply(lambda row: _gap_size(_parse_nested(row.get("target_weight_gap"))), axis=1)
    recent = _recent_rebalances(audit)
    notable = _notable_rebalances(audit)
    return {
        "rebalance_audit_rows": int(len(audit)),
        "recent_count": int(len(recent)),
        "max_gap_signal_date": _row_value(audit, gap_sizes.idxmax(), "signal_date") if not gap_sizes.empty else None,
        "max_gap": float(gap_sizes.max()) if not gap_sizes.empty else 0.0,
        "most_rejected_signal_date": _row_value(audit, rejected_counts.idxmax(), "signal_date") if not rejected_counts.empty else None,
        "max_rejected_orders": int(rejected_counts.max()) if not rejected_counts.empty else 0,
        "most_partial_signal_date": _row_value(audit, partial_counts.idxmax(), "signal_date") if not partial_counts.empty else None,
        "max_partial_orders": int(partial_counts.max()) if not partial_counts.empty else 0,
        "notable_count": int(len(notable)),
    }


def _data_quality_summary(data_quality: pd.DataFrame, warnings: list[str]) -> dict[str, Any]:
    if data_quality.empty:
        return {"available": False, "message": "缺少 data_quality.csv"}
    status = data_quality.get("status", pd.Series(dtype=str)).fillna("").astype(str)
    errors = data_quality.get("errors", pd.Series(dtype=object)).apply(lambda value: len(_parse_nested(value) or []))
    warn_counts = data_quality.get("warnings", pd.Series(dtype=object)).apply(lambda value: len(_parse_nested(value) or []))
    return {
        "available": True,
        "symbol_count": int(len(data_quality)),
        "error_symbol_count": int((status == "error").sum()),
        "warning_symbol_count": int((status == "warning").sum()),
        "total_error_count": int(errors.sum()) if not errors.empty else 0,
        "total_warning_count": int(warn_counts.sum()) if not warn_counts.empty else 0,
        "has_serious_issue": bool((status == "error").any()),
    }


def _best_run_summary(base_dir: Path, run_id: str, best_metric: str, warnings: list[str]) -> dict[str, Any]:
    index_result = build_run_index(base_dir)
    warnings.extend(index_result.warnings)
    result = compare_current_to_best(index_result.index, run_id, metric=best_metric, exclude_archived=True)
    warnings.extend(result.warnings)
    if result.summary.empty:
        return {"available": False, "message": "历史 run 不足或指标缺失"}
    row = result.summary.iloc[0].to_dict()
    row["available"] = True
    return row


def _monte_carlo_summary(payload: dict[str, Any]) -> dict[str, Any]:
    if not payload:
        return {}
    summary = dict(payload.get("summary") if isinstance(payload.get("summary"), dict) else payload)
    for key in [
        "simulation_count",
        "confidence_level",
        "realized_total_return",
        "realized_max_drawdown",
        "realized_sharpe",
        "realized_return_percentile",
    ]:
        if key in payload:
            summary.setdefault(key, payload.get(key))
    return summary


def _monte_carlo_tables(payload: dict[str, Any]) -> dict[str, pd.DataFrame]:
    if not payload:
        return {}
    tables: dict[str, pd.DataFrame] = {}
    for key in [
        "return_distribution",
        "drawdown_distribution",
        "sharpe_distribution",
        "confidence_band",
    ]:
        value = payload.get(key)
        if isinstance(value, list):
            tables[f"monte_carlo_{key}"] = pd.DataFrame(value)
    return tables


def _key_findings(
    *,
    benchmark_summary: dict[str, Any],
    performance_summary: dict[str, Any],
    execution_summary: dict[str, Any],
    risk_summary: dict[str, Any],
    data_quality_summary: dict[str, Any],
    best_run_summary: dict[str, Any],
    monte_carlo_summary: dict[str, Any],
    attribution_summary: dict[str, Any],
    statistical_test_summary: dict[str, Any],
    capacity_summary: dict[str, Any],
    tca_summary: dict[str, Any],
    warnings: list[str],
) -> list[str]:
    findings: list[str] = []
    if benchmark_summary.get("enabled") and benchmark_summary.get("strategy_excess_return") is not None:
        excess = float(benchmark_summary["strategy_excess_return"])
        direction = "跑赢" if excess >= 0 else "跑输"
        findings.append(f"该 run {direction} benchmark {abs(excess):.2%}。")
    else:
        findings.append("缺少 benchmark 数据或未启用 benchmark。")
    if performance_summary.get("max_drawdown") is not None:
        findings.append(f"最大回撤为 {float(performance_summary['max_drawdown']):.2%}。")
    rejected = int(execution_summary.get("rejected_order_count") or 0)
    if rejected:
        reasons = execution_summary.get("most_common_reject_reasons") or {}
        main_reason = next(iter(reasons), "unknown")
        findings.append(f"共有 {rejected} 笔订单被拒绝，主要原因是 {main_reason}。")
    partial = int(execution_summary.get("partially_filled_order_count") or 0)
    if partial:
        findings.append(f"共有 {partial} 笔订单发生部分成交。")
    risk_count = int(risk_summary.get("risk_adjustment_rebalance_count") or 0)
    if risk_count:
        rules = risk_summary.get("most_common_risk_rules") or {}
        main_rule = next(iter(rules), "unknown")
        findings.append(f"{risk_count} 次调仓发生风险层调整，主要规则为 {main_rule}。")
    else:
        findings.append("未发现风险层调整记录。")
    if data_quality_summary.get("available"):
        findings.append(
            f"数据质量检查发现 {data_quality_summary.get('total_warning_count', 0)} 个 warning、"
            f"{data_quality_summary.get('total_error_count', 0)} 个 error。"
        )
    else:
        findings.append("缺少 data quality artifact。")
    if best_run_summary.get("available"):
        findings.append(
            f"该 run 按 {best_run_summary.get('metric')} 排名第 "
            f"{best_run_summary.get('current_rank')} / {best_run_summary.get('total_candidates')}。"
        )
    percentile = _number(monte_carlo_summary.get("realized_return_percentile"))
    if percentile is not None:
        findings.append(f"Monte Carlo 中真实收益位于模拟收益分布的 {percentile:.2%} 分位。")
    if attribution_summary.get("available"):
        findings.append(f"Brinson 归因总超额收益为 {float(attribution_summary.get('total_excess_return') or 0.0):.2%}。")
    if statistical_test_summary.get("available") and statistical_test_summary.get("p_value") is not None:
        findings.append(f"策略收益统计检验 p-value 为 {float(statistical_test_summary['p_value']):.4f}。")
    if capacity_summary.get("estimated_capacity") is not None:
        findings.append(f"估计策略容量约为 {float(capacity_summary['estimated_capacity']):,.0f}。")
    if tca_summary.get("order_count"):
        findings.append(f"TCA 平均 implementation shortfall 为 {float(tca_summary.get('average_implementation_shortfall_bps') or 0.0):.2f} bps。")
    if warnings:
        findings.append(f"报告构建过程中记录了 {len(warnings)} 条 warning。")
    return findings


def _chart_data(equity: pd.DataFrame, benchmark: pd.DataFrame) -> dict[str, pd.DataFrame]:
    data: dict[str, pd.DataFrame] = {}
    if not equity.empty:
        data["equity_curve"] = equity.copy()
        if {"date", "value"}.issubset(equity.columns):
            drawdown = equity[["date", "value"]].copy()
            values = pd.to_numeric(drawdown["value"], errors="coerce")
            drawdown["drawdown"] = values / values.cummax() - 1.0
            data["drawdown"] = drawdown[["date", "drawdown"]]
    if not benchmark.empty:
        data["benchmark"] = benchmark.copy()
    return data


def _recent_rebalances(audit: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    if audit.empty:
        return pd.DataFrame()
    columns = [column for column in ["rebalance_id", "signal_date", "audit_status", "main_reason_for_gap", "human_readable_summary"] if column in audit.columns]
    return audit.tail(n)[columns].copy()


def _notable_rebalances(audit: pd.DataFrame) -> pd.DataFrame:
    if audit.empty:
        return pd.DataFrame()
    frame = audit.copy()
    frame["_gap_size"] = frame.apply(lambda row: _gap_size(_parse_nested(row.get("target_weight_gap"))), axis=1)
    frame["_rejected_count"] = frame.apply(lambda row: len(_parse_nested(row.get("rejected_orders")) or []), axis=1)
    frame["_partial_count"] = frame.apply(lambda row: len(_parse_nested(row.get("partially_filled_orders")) or []), axis=1)
    frame = frame.sort_values(["_gap_size", "_rejected_count", "_partial_count"], ascending=False).head(5)
    columns = [column for column in ["rebalance_id", "signal_date", "main_reason_for_gap", "human_readable_summary", "_gap_size", "_rejected_count", "_partial_count"] if column in frame.columns]
    return frame[columns].copy()


def _rejected_mask(orders: pd.DataFrame) -> pd.Series:
    if orders.empty:
        return pd.Series(dtype=bool)
    rejected = pd.Series(False, index=orders.index)
    if "status" in orders.columns:
        rejected = rejected | orders["status"].fillna("").astype(str).str.lower().isin({"rejected", "canceled", "cancelled", "margin"})
    if "reject_reason" in orders.columns:
        reasons = orders["reject_reason"].fillna("").astype(str)
        rejected = rejected | (reasons != "")
    return rejected


def _partial_mask(orders: pd.DataFrame) -> pd.Series:
    if orders.empty:
        return pd.Series(dtype=bool)
    partial = pd.Series(False, index=orders.index)
    if "constraint_status" in orders.columns:
        partial = partial | (orders["constraint_status"].fillna("").astype(str) == "partially_filled")
    if "status" in orders.columns:
        partial = partial | (orders["status"].fillna("").astype(str).str.lower() == "partially_filled")
    return partial


def _value_counts(values: pd.Series | None) -> dict[str, int]:
    if values is None:
        return {}
    cleaned = values.fillna("").astype(str)
    cleaned = cleaned[cleaned != ""]
    return {str(key): int(value) for key, value in cleaned.value_counts().head(5).items()}


def _counts(values: list[str]) -> dict[str, int]:
    if not values:
        return {}
    return {str(key): int(value) for key, value in pd.Series(values).value_counts().head(5).items()}


def _parse_nested(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, float) and pd.isna(value):
        return None
    if isinstance(value, (dict, list)):
        return value
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except Exception:
        try:
            return ast.literal_eval(text)
        except Exception:
            return text


def _dict_differs(raw: dict[str, Any], constrained: dict[str, Any]) -> bool:
    keys = set(raw) | set(constrained)
    for key in keys:
        if abs(float(raw.get(key) or 0.0) - float(constrained.get(key) or 0.0)) > 1e-9:
            return True
    return False


def _gap_size(value: Any) -> float:
    if not isinstance(value, dict):
        return 0.0
    total = 0.0
    for item in value.values():
        if isinstance(item, dict):
            total += abs(float(item.get("weight_gap") or 0.0))
    return total


def _row_value(frame: pd.DataFrame, index: Any, column: str) -> Any:
    if frame.empty or column not in frame.columns:
        return None
    try:
        return frame.loc[index, column]
    except Exception:
        return None


def _number(value: Any) -> float | None:
    if value is None:
        return None
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return None
    return float(numeric)


def _estimate_annual_return(values: Any) -> float | None:
    if values is None:
        return None
    series = pd.to_numeric(values, errors="coerce").dropna()
    if len(series) < 2:
        return None
    total_return = float(series.iloc[-1] / series.iloc[0] - 1.0) if series.iloc[0] else None
    if total_return is None or total_return <= -1:
        return total_return
    return float((1.0 + total_return) ** (252.0 / max(len(series) - 1, 1)) - 1.0)


def _max_drawdown(values: Any) -> float | None:
    if values is None:
        return None
    series = pd.to_numeric(values, errors="coerce").dropna()
    if series.empty:
        return None
    drawdown = series / series.cummax() - 1.0
    return float(drawdown.min())


def _safe_ratio(a: Any, b: Any) -> float | None:
    numerator = _number(a)
    denominator = _number(b)
    if numerator is None or denominator in (None, 0.0):
        return None
    return float(numerator / denominator)


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _markdown_dict(payload: dict[str, Any]) -> str:
    if not payload:
        return "无数据"
    return "\n".join(f"- `{key}`: {_serialize_markdown(value)}" for key, value in payload.items())


def _markdown_list(values: list[str]) -> str:
    return "\n".join(f"- {value}" for value in values) if values else "- 无"


def _serialize_markdown(value: Any) -> str:
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _warnings_from_config(config: dict[str, Any]) -> list[str]:
    warnings_list = _string_list(config.get("universe_warnings"))
    warnings_list.extend(_string_list(config.get("corporate_action_warnings")))
    return warnings_list


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, tuple):
        return [str(item) for item in value if str(item).strip()]
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    return [str(value)]
