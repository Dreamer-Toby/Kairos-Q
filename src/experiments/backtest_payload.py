from __future__ import annotations

from dataclasses import is_dataclass
from datetime import date
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from src.analysis import BenchmarkConfig, analyze_benchmark, analyze_performance, build_rebalance_audit, calculate_trade_stats
from src.config import REPORTS_DIR
from src.data import (
    assess_market_data_quality,
    build_corporate_action_warnings,
    build_survivorship_warnings,
    build_universe_provider,
    get_data_provider,
)
from src.engines import BacktestConfig, get_backtest_engine
from src.experiments.batch_runner import BatchRunPayload
from src.market import CashPolicy, MarketRule
from src.risk import PortfolioConstraintConfig
from src.strategies import default_registry


def run_backtest_payload(config: Mapping[str, Any]) -> BatchRunPayload:
    strategy_id = str(config["strategy_id"])
    symbols = [str(symbol) for symbol in config.get("symbols", [])]
    start_date = _date_value(config.get("start_date"))
    end_date = _date_value(config.get("end_date"))
    initial_cash = float(config.get("initial_cash", 1_000_000.0))
    commission = float(config.get("commission", 0.0003))
    data_provider_id = str(config.get("data_provider_id") or config.get("data_provider") or "akshare")
    backtest_engine_id = str(config.get("backtest_engine_id") or "backtrader")
    adjust = str(config.get("adjust") or "qfq")
    use_cache = bool(config.get("use_cache", True))
    generate_report = bool(config.get("generate_report", False))
    strategy_params = _as_dict(config.get("strategy_params"))
    universe_mode = str(config.get("universe_mode") or "manual")
    universe_config = _as_dict(config.get("universe_config"))

    provider = get_data_provider(data_provider_id)
    engine = get_backtest_engine(backtest_engine_id)
    strategy = default_registry().create(strategy_id)
    market_rule = _coerce_dataclass(config.get("market_rule") or config.get("market_rules"), MarketRule)
    cash_policy = _coerce_dataclass(config.get("cash_policy"), CashPolicy)
    portfolio_constraints = _coerce_dataclass(
        config.get("portfolio_constraints") or config.get("risk_constraints"),
        PortfolioConstraintConfig,
    )
    benchmark_config = _coerce_dataclass(config.get("benchmark") or config.get("benchmark_config"), BenchmarkConfig)
    universe_provider = build_universe_provider(
        universe_mode=universe_mode,
        base_symbols=symbols,
        universe_config=universe_config,
    )

    market_data = provider.get_history(
        symbols=symbols,
        start_date=start_date,
        end_date=end_date,
        adjust=adjust,
        use_cache=use_cache,
    )
    data_quality = assess_market_data_quality(market_data)
    if not data_quality.empty and (data_quality["status"] == "error").any():
        raise ValueError("数据质量检查发现 error，已跳过该 run。")
    universe_warnings = build_survivorship_warnings(symbols, start_date, end_date, universe_provider, market_data=market_data)
    corporate_action_warnings = build_corporate_action_warnings(symbols, start_date, end_date)

    result = engine.run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            initial_cash=initial_cash,
            commission=commission,
            strategy_params=strategy_params,
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            universe_provider=universe_provider,
        ),
    )
    report_path = REPORTS_DIR / f"{strategy_id}_{pd.Timestamp.now():%Y%m%d_%H%M%S}.html"
    report = analyze_performance(
        result.equity_curve,
        initial_cash=initial_cash,
        generate_quantstats=generate_report,
        report_path=report_path,
    )
    report.metrics.update(calculate_trade_stats(result.orders, result.trades))
    report.metrics["universe_mode"] = universe_mode
    report.metrics["universe_warnings"] = list(universe_warnings)
    report.metrics["corporate_action_warnings"] = list(corporate_action_warnings)
    report.warnings.extend(universe_warnings)
    report.warnings.extend(corporate_action_warnings)
    audit = build_rebalance_audit(result)
    benchmark = analyze_benchmark(
        strategy_equity_curve=result.equity_curve,
        market_data=market_data,
        initial_cash=initial_cash,
        symbols=symbols,
        config=benchmark_config,
    )
    export_config = dict(config)
    export_config.update(
        {
            "strategy_id": strategy_id,
            "symbols": symbols,
            "start_date": str(start_date),
            "end_date": str(end_date),
            "initial_cash": initial_cash,
            "commission": commission,
            "data_provider_id": data_provider_id,
            "backtest_engine_id": backtest_engine_id,
            "adjust": adjust,
            "use_cache": use_cache,
            "strategy_params": strategy_params,
            "market_rule": market_rule,
            "cash_policy": cash_policy,
            "portfolio_constraints": portfolio_constraints,
            "benchmark": benchmark_config,
            "universe_mode": universe_mode,
            "universe_config": universe_provider.to_dict() if universe_provider is not None else universe_config,
            "universe_warnings": universe_warnings,
            "corporate_action_warnings": corporate_action_warnings,
        }
    )
    return BatchRunPayload(
        strategy_id=strategy_id,
        config=export_config,
        result=result,
        performance_summary=report.metrics,
        benchmark=benchmark.equity_curve,
        rebalance_audit=audit,
        data_quality=data_quality,
        report_path=report.quantstats_report_path,
    )


def _date_value(value: Any) -> date:
    return pd.Timestamp(value).date()


def _as_dict(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _coerce_dataclass(value: Any, cls: type) -> Any:
    if isinstance(value, cls):
        return value
    if is_dataclass(value):
        return value
    if isinstance(value, Mapping):
        supported = {key: item for key, item in value.items() if key in cls.__dataclass_fields__}
        return cls(**supported)
    return cls()
