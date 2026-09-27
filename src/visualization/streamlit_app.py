from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from src.analysis import (
    BenchmarkConfig,
    analyze_benchmark,
    analyze_performance,
    analyze_ic,
    build_batch_index,
    build_batch_report,
    build_rebalance_audit,
    build_run_index,
    build_run_report,
    compare_experiment,
    compare_current_to_best,
    compare_runs,
    compute_factor_panel,
    compute_forward_returns_from_prices,
    diff_run_configs,
    export_backtest_run,
    export_batch_report_markdown,
    export_run_report_markdown,
    factor_correlation_matrix,
    factor_decay,
    industry_exposure_analysis,
    list_batches,
    load_batch_summary,
    parse_tags,
    parameter_sensitivity_heatmap,
    quantile_analysis,
    calculate_trade_stats,
    update_run_metadata,
    MonteCarloSimulator,
    WalkForwardEngine,
)
from src.broker import ReconciliationEngine, SimulatedBroker, default_registry as default_broker_registry
from src.config import (
    AppDefaults,
    BATCHES_DIR,
    CACHE_DIR,
    CONFIGS_DIR,
    CSV_DATA_DIR,
    DEFAULT_ETF_POOL,
    LOGS_DIR,
    PAPER_TRADING_DIR,
    PRESETS_DIR,
    REPORTS_DIR,
    RUNS_DIR,
)
from src.data.daily_cache import DailyCache, completed_daily_date
from src.market.instruments import market_for_symbol, currency_for_symbol, completed_market_date
from src.visualization.daily_dashboard import initialize_ui
from src.config_presets import delete_preset, list_presets, load_preset, save_preset, validate_preset
from src.data import (
    CacheManager,
    CorporateActionLog,
    IndustryProvider,
    FileSignalIngester,
    MarketDB,
    SignalStore,
    TradingCalendar,
    assess_market_data_quality,
    build_corporate_action_warnings,
    build_survivorship_warnings,
    build_universe_provider,
    get_data_provider,
    import_csv_file,
    list_csv_files,
    load_latest_fundamentals_as_of,
    load_universe_registry,
    preview_csv_file,
    delete_universe_registry_record,
    UNIVERSE_REGISTRY_PATH,
    upsert_universe_registry_record,
    validate_csv_for_import,
)
from src.data.realtime import default_registry as default_realtime_registry
from src.engines import BacktestConfig, get_backtest_engine
from src.experiments import parameter_grid_preview, parse_parameter_grid, run_backtest_payload, run_batch
from src.logging import read_recent_audit_events, read_recent_logs
from src.market import AssetType, CashPolicy, MarketRule, get_asset_profile, get_asset_type
from src.notifications import load_notification_config, read_notification_log
from src.oms import KillSwitch, ManualOverride, OrderDirection, OrderManager, PreTradeConfig, RealTimeRiskController
from src.paper_trading import PaperTradingEngine, list_paper_sessions, load_paper_session
from src.recovery import BackupManager, CheckpointManager, RecoveryManager
from src.risk import PortfolioConstraintConfig
from src.scheduler import HealthChecker, TaskScheduler
from src.strategies import default_registry
from src.strategies.base import StrategySpec
from src.factors import default_registry as default_factor_registry
from src.factors.base import FactorSpec
from src.optimization import optimizer_ids
from src.analysis import analyze_tca
from src.visualization import (
    plot_drawdown_curve,
    plot_equity_curve,
    plot_equity_comparison,
    plot_excess_return_curve,
    plot_multi_run_curve,
    plot_monthly_returns,
)


def _default_page_context() -> dict[str, Any]:
    defaults = AppDefaults()
    symbols = list(DailyCache().watchlist())
    if symbols:
        primary = "US" if any(market_for_symbol(s) == "US" for s in symbols) else market_for_symbol(symbols[0])
        symbols = [s for s in symbols if market_for_symbol(s) == primary]
    history_end = min((completed_market_date(s) for s in symbols), default=completed_daily_date())
    benchmark_config = BenchmarkConfig()
    market_rule = defaults.market_rule
    cash_policy = CashPolicy()
    portfolio_constraints = PortfolioConstraintConfig()
    return {
        "strategy_id": default_registry().specs()[0].strategy_id,
        "symbols": symbols,
        "start_date": history_end - timedelta(days=364),
        "end_date": history_end,
        "initial_cash": float(defaults.initial_cash),
        "commission": float(defaults.commission),
        "use_cache": True,
        "generate_report": False,
        "strategy_params": {},
        "data_provider_id": defaults.data_provider,
        "backtest_engine_id": defaults.backtest_engine,
        "adjust": defaults.data_adjust,
        "market_rule": market_rule,
        "cash_policy": cash_policy,
        "portfolio_constraints": portfolio_constraints,
        "benchmark_config": benchmark_config,
        "universe_mode": "static",
        "universe_config": {},
    }


def _default_base_config() -> dict[str, Any]:
    ctx = _default_page_context()
    return _current_base_config(
        strategy_id=ctx["strategy_id"],
        symbols=ctx["symbols"],
        start_date=ctx["start_date"],
        end_date=ctx["end_date"],
        initial_cash=ctx["initial_cash"],
        commission=ctx["commission"],
        use_cache=ctx["use_cache"],
        generate_report=ctx["generate_report"],
        strategy_params=ctx["strategy_params"],
        data_provider_id=ctx["data_provider_id"],
        backtest_engine_id=ctx["backtest_engine_id"],
        adjust=ctx["adjust"],
        market_rule=ctx["market_rule"],
        cash_policy=ctx["cash_policy"],
        portfolio_constraints=ctx["portfolio_constraints"],
        benchmark_config=ctx["benchmark_config"],
        universe_mode=ctx["universe_mode"],
        universe_config=ctx["universe_config"],
    )


def render_backtest_page() -> None:
    initialize_ui()
    defaults = AppDefaults()
    registry = default_registry()

    st.title("日线策略回测")
    with st.sidebar:
        st.header("回测设置")
        preset_config = _render_preset_loader()
        selected_spec = _render_strategy_selector(registry.specs(), preset_config.get("strategy_id"))
        data_provider_id = _render_data_provider_selector(
            str(preset_config.get("data_provider") or preset_config.get("data_provider_id") or defaults.data_provider)
        )
        symbols = _render_symbol_input(preset_config.get("symbols"))
        universe_mode, universe_config = _render_universe_settings(
            symbols,
            preset_config.get("universe_mode"),
            preset_config.get("universe_config"),
        )
        history_end = min((completed_market_date(s) for s in symbols), default=completed_daily_date())
        start_date = st.date_input("开始日期", value=_date_from_preset(preset_config.get("start_date"), history_end - timedelta(days=364)))
        end_date = st.date_input("结束日期", value=_date_from_preset(preset_config.get("end_date"), history_end))
        initial_cash = st.number_input("初始资金", min_value=1_000.0, value=float(preset_config.get("initial_cash") or defaults.initial_cash), step=10_000.0)
        commission = st.number_input(
            "手续费率",
            min_value=0.0,
            max_value=0.05,
            value=float(preset_config.get("commission") or defaults.commission),
            step=0.0001,
            format="%.4f",
        )
        use_cache = st.checkbox("使用本地缓存", value=True)
        generate_report = st.checkbox("生成 QuantStats 报告", value=False)
        benchmark_config = _render_benchmark_settings()
        market_rule, cash_policy = _render_execution_settings(defaults.market_rule, symbols)
        portfolio_constraints = _render_portfolio_constraints()
        st.header("策略参数")
        strategy_params = _render_strategy_params(selected_spec, preset_config.get("strategy_params"))
        _render_preset_saver(
            strategy_id=selected_spec.strategy_id,
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            initial_cash=float(initial_cash),
            commission=float(commission),
            strategy_params=strategy_params,
            data_provider_id=data_provider_id,
            benchmark_config=benchmark_config,
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            universe_mode=universe_mode,
            universe_config=universe_config,
        )
        run_clicked = st.button("运行回测", type="primary", use_container_width=True)

    inputs_valid = True
    if start_date >= end_date:
        st.warning("开始日期必须早于结束日期。")
        inputs_valid = False
    if not symbols:
        st.warning("请输入至少一个 ETF 代码。")
        inputs_valid = False
    if run_clicked and inputs_valid:
        _run_backtest(
            strategy_id=selected_spec.strategy_id,
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            initial_cash=float(initial_cash),
            commission=float(commission),
            use_cache=use_cache,
            generate_report=generate_report,
            strategy_params=strategy_params,
            data_provider_id=data_provider_id,
            backtest_engine_id=defaults.backtest_engine,
            adjust=defaults.data_adjust,
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            benchmark_config=benchmark_config,
        )
    elif not run_clicked:
        st.info("在左侧选择策略和参数后，点击运行回测。")


def main() -> None:
    initialize_ui()
    defaults = AppDefaults()
    registry = default_registry()

    st.title("日线策略回测")

    with st.sidebar:
        st.header("回测设置")
        preset_config = _render_preset_loader()
        selected_spec = _render_strategy_selector(registry.specs(), preset_config.get("strategy_id"))
        data_provider_id = _render_data_provider_selector(
            str(preset_config.get("data_provider") or preset_config.get("data_provider_id") or defaults.data_provider)
        )
        symbols = _render_symbol_input(preset_config.get("symbols"))
        universe_mode, universe_config = _render_universe_settings(
            symbols,
            preset_config.get("universe_mode"),
            preset_config.get("universe_config"),
        )

        history_end = min((completed_market_date(s) for s in symbols), default=completed_daily_date())
        start_date = st.date_input("开始日期", value=_date_from_preset(preset_config.get("start_date"), history_end - timedelta(days=364)))
        end_date = st.date_input("结束日期", value=_date_from_preset(preset_config.get("end_date"), history_end))
        initial_cash = st.number_input(
            "初始资金",
            min_value=1_000.0,
            value=float(preset_config.get("initial_cash") or defaults.initial_cash),
            step=10_000.0,
        )
        commission = st.number_input(
            "手续费率",
            min_value=0.0,
            max_value=0.05,
            value=float(preset_config.get("commission") or defaults.commission),
            step=0.0001,
            format="%.4f",
        )
        use_cache = st.checkbox("使用本地缓存", value=True)
        generate_report = st.checkbox("生成 QuantStats 报告", value=False)
        benchmark_config = _render_benchmark_settings()
        market_rule, cash_policy = _render_execution_settings(defaults.market_rule, symbols)
        portfolio_constraints = _render_portfolio_constraints()

        st.header("策略参数")
        strategy_params = _render_strategy_params(selected_spec, preset_config.get("strategy_params"))
        _render_preset_saver(
            strategy_id=selected_spec.strategy_id,
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            initial_cash=float(initial_cash),
            commission=float(commission),
            strategy_params=strategy_params,
            data_provider_id=data_provider_id,
            benchmark_config=benchmark_config,
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            universe_mode=universe_mode,
            universe_config=universe_config,
        )
        run_clicked = st.button("运行回测", type="primary", use_container_width=True)

    page_tabs = st.tabs(
        [
            "运行回测",
            "历史回测 / Run History",
            "Batch Experiments / 批量实验",
            "数据管理 / Data Manager",
            "Factor Analysis / 因子分析",
            "Strategy Sandbox / 策略沙箱",
            "Paper Trading / 模拟交易",
            "System / 系统管理",
        ]
    )
    with page_tabs[0]:
        inputs_valid = True
        if start_date >= end_date:
            st.warning("开始日期必须早于结束日期。")
            inputs_valid = False
        if not symbols:
            st.warning("请输入至少一个 ETF 代码。")
            inputs_valid = False
        if run_clicked and inputs_valid:
            _run_backtest(
                strategy_id=selected_spec.strategy_id,
                symbols=symbols,
                start_date=start_date,
                end_date=end_date,
                initial_cash=float(initial_cash),
                commission=float(commission),
                use_cache=use_cache,
                generate_report=generate_report,
                strategy_params=strategy_params,
                data_provider_id=data_provider_id,
                backtest_engine_id=defaults.backtest_engine,
                adjust=defaults.data_adjust,
                market_rule=market_rule,
                cash_policy=cash_policy,
                portfolio_constraints=portfolio_constraints,
                benchmark_config=benchmark_config,
            )
        elif not run_clicked:
            st.info("在左侧选择策略和参数后，点击运行回测。")

    with page_tabs[1]:
        _render_run_history()

    with page_tabs[2]:
        current_base_config = _current_base_config(
            strategy_id=selected_spec.strategy_id,
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            initial_cash=float(initial_cash),
            commission=float(commission),
            use_cache=use_cache,
            generate_report=generate_report,
            strategy_params=strategy_params,
            data_provider_id=data_provider_id,
            backtest_engine_id=defaults.backtest_engine,
            adjust=defaults.data_adjust,
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            benchmark_config=benchmark_config,
            universe_mode=universe_mode,
            universe_config=universe_config,
        )
        _render_batch_experiments(current_base_config)

    with page_tabs[3]:
        _render_data_manager()

    with page_tabs[4]:
        _render_factor_analysis(
            default_symbols=symbols,
            default_start_date=start_date,
            default_end_date=end_date,
            default_provider_id=data_provider_id,
            default_adjust=defaults.data_adjust,
        )

    with page_tabs[5]:
        _render_strategy_sandbox(
            default_symbols=symbols,
            default_start_date=start_date,
            default_end_date=end_date,
            initial_cash=float(initial_cash),
            commission=float(commission),
            data_provider_id=data_provider_id,
            backtest_engine_id=defaults.backtest_engine,
            adjust=defaults.data_adjust,
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            benchmark_config=benchmark_config,
        )

    with page_tabs[6]:
        _render_paper_trading(
            default_strategy_id=selected_spec.strategy_id,
            default_symbols=symbols,
            initial_cash=float(initial_cash),
            commission=float(commission),
            data_provider_id=data_provider_id,
            adjust=defaults.data_adjust,
            market_rule=market_rule,
            portfolio_constraints=portfolio_constraints,
        )

    with page_tabs[7]:
        _render_system_management()


def _render_run_history() -> None:
    st.subheader("历史回测 / Run History")
    if st.button("刷新 Run Index"):
        st.cache_data.clear()

    index_result = _cached_run_index(str(RUNS_DIR))
    run_index = _empty_if_none(index_result.index)
    for warning in index_result.warnings:
        st.warning(warning)

    if run_index.empty:
        st.info(f"暂无历史 run。导出回测后会出现在这里：{RUNS_DIR}")
        return

    strategy_options = ["全部", *sorted(value for value in run_index["strategy_id"].dropna().astype(str).unique() if value)]
    status_options = ["全部", *sorted(value for value in run_index["status"].dropna().astype(str).unique() if value)]
    sort_options = [
        "run_score",
        "total_return",
        "annual_return",
        "sharpe",
        "max_drawdown",
        "strategy_excess_return",
        "created_at",
    ]
    filter_cols = st.columns(4)
    selected_strategy = filter_cols[0].selectbox("按策略过滤", strategy_options)
    selected_status = filter_cols[1].selectbox("按状态过滤", status_options)
    favorite_only = filter_cols[2].checkbox("只看收藏", value=False)
    show_archived = filter_cols[3].checkbox("显示归档", value=False)
    tag_filter = st.text_input("按 tags 过滤", value="", placeholder="例如：baseline 或 momentum")
    sort_metric = st.selectbox("排序字段", sort_options, index=0)

    filtered = run_index.copy()
    if selected_strategy != "全部":
        filtered = filtered[filtered["strategy_id"].astype(str) == selected_strategy]
    if selected_status != "全部":
        filtered = filtered[filtered["status"].astype(str) == selected_status]
    if favorite_only and "favorite" in filtered.columns:
        filtered = filtered[filtered["favorite"].fillna(False).astype(bool)]
    if not show_archived and "archived" in filtered.columns:
        filtered = filtered[~filtered["archived"].fillna(False).astype(bool)]
    if tag_filter.strip() and "tags" in filtered.columns:
        filtered = filtered[filtered["tags"].astype(str).str.contains(tag_filter.strip(), case=False, na=False)]
    if sort_metric in filtered.columns:
        ascending = sort_metric == "max_drawdown"
        filtered = filtered.sort_values(sort_metric, ascending=ascending, na_position="last")

    st.dataframe(filtered, use_container_width=True)
    st.download_button(
        "下载 Run Index CSV",
        data=filtered.to_csv(index=False).encode("utf-8-sig"),
        file_name="run_index.csv",
        mime="text/csv",
    )

    run_ids = filtered["run_id"].astype(str).tolist()
    if not run_ids:
        st.info("当前过滤条件下没有 run。")
        return

    _render_run_metadata_editor(filtered, run_ids)

    selected_runs = st.multiselect("选择多个 run 做对比", run_ids, default=run_ids[: min(3, len(run_ids))])
    if len(selected_runs) < 1:
        st.info("请选择至少一个 run。")
        return

    comparison = compare_runs(RUNS_DIR, selected_runs)
    for warning in comparison.warnings:
        st.warning(warning)

    st.subheader("指标对比")
    st.dataframe(_empty_if_none(comparison.comparison_metrics), use_container_width=True)
    st.download_button(
        "下载 Comparison Metrics CSV",
        data=_empty_if_none(comparison.comparison_metrics).to_csv(index=False).encode("utf-8-sig"),
        file_name="run_comparison_metrics.csv",
        mime="text/csv",
    )

    if not comparison.comparison_equity_curve.empty:
        st.plotly_chart(
            plot_multi_run_curve(comparison.comparison_equity_curve, title="多 Run 净值曲线", yaxis_title="净值"),
            use_container_width=True,
        )
    else:
        st.info("选中的 run 没有可共同对齐的净值曲线。")

    if not comparison.comparison_drawdown.empty:
        st.plotly_chart(
            plot_multi_run_curve(
                comparison.comparison_drawdown,
                title="多 Run 回撤曲线",
                yaxis_title="回撤",
                percent=True,
            ),
            use_container_width=True,
        )

    st.subheader("订单与调仓统计")
    count_columns = [
        "run_id",
        "order_count",
        "rebalance_count",
        "rejected_order_count",
        "partially_filled_order_count",
    ]
    if not comparison.comparison_metrics.empty:
        st.dataframe(comparison.comparison_metrics[count_columns], use_container_width=True)
    if not comparison.ranking.empty:
        st.subheader("简单排名")
        st.dataframe(comparison.ranking, use_container_width=True)

    _render_run_report(run_ids)
    _render_config_diff(run_ids)
    _render_current_vs_best(run_index, run_ids)


def _render_run_report(run_ids: list[str]) -> None:
    with st.expander("Run Report / 单次实验报告", expanded=False):
        selected_run = st.selectbox("选择 report run", run_ids, key="report_run")
        best_metric = st.selectbox(
            "Best Run 对比指标",
            ["run_score", "total_return", "annual_return", "sharpe", "max_drawdown", "strategy_excess_return"],
            key="report_best_metric",
        )
        report = build_run_report(RUNS_DIR, selected_run, best_metric=best_metric)
        for warning in report.warnings:
            st.warning(warning)

        st.markdown(f"### {report.metadata.get('title') or report.run_id}")
        st.caption(report.metadata.get("notes") or "")
        st.write(
            {
                "run_id": report.run_id,
                "tags": report.metadata.get("tags"),
                "favorite": report.metadata.get("favorite"),
                "archived": report.metadata.get("archived"),
            }
        )

        perf = report.performance_summary
        metric_cols = st.columns(4)
        metric_cols[0].metric("总收益", _format_pct(perf.get("total_return")))
        metric_cols[1].metric("年化收益", _format_pct(perf.get("annual_return")))
        metric_cols[2].metric("最大回撤", _format_pct(perf.get("max_drawdown")))
        metric_cols[3].metric("Sharpe", _format_number(perf.get("sharpe")))

        st.subheader("Key Findings")
        for finding in report.key_findings:
            st.write(f"- {finding}")

        chart_data = report.chart_data
        equity = chart_data.get("equity_curve", pd.DataFrame())
        if not equity.empty and {"date", "value"}.issubset(equity.columns):
            equity_series = pd.Series(pd.to_numeric(equity["value"], errors="coerce").values, index=pd.to_datetime(equity["date"]))
            st.plotly_chart(plot_equity_curve(equity_series.dropna()), use_container_width=True)
        drawdown = chart_data.get("drawdown", pd.DataFrame())
        if not drawdown.empty and {"date", "drawdown"}.issubset(drawdown.columns):
            drawdown_series = pd.Series(pd.to_numeric(drawdown["drawdown"], errors="coerce").values, index=pd.to_datetime(drawdown["date"]))
            st.plotly_chart(plot_drawdown_curve(drawdown_series.dropna()), use_container_width=True)
        benchmark = chart_data.get("benchmark", pd.DataFrame())
        if not benchmark.empty and {"date", "strategy_value", "benchmark_value"}.issubset(benchmark.columns):
            benchmark = benchmark.copy()
            benchmark["date"] = pd.to_datetime(benchmark["date"])
            st.plotly_chart(
                plot_equity_comparison(
                    benchmark.set_index("date")["strategy_value"],
                    benchmark.set_index("date")["benchmark_value"],
                ),
                use_container_width=True,
            )

        summary_tabs = st.tabs(["配置", "绩效/Benchmark", "执行/约束", "调仓/数据质量", "Best Run"])
        with summary_tabs[0]:
            st.json(report.config_summary)
        with summary_tabs[1]:
            st.json({"performance": report.performance_summary, "benchmark": report.benchmark_summary})
        with summary_tabs[2]:
            st.json(
                {
                    "execution": report.execution_summary,
                    "risk": report.risk_summary,
                    "market_constraints": report.market_constraint_summary,
                }
            )
        with summary_tabs[3]:
            st.json({"rebalance": report.rebalance_summary, "data_quality": report.data_quality_summary})
            recent = report.tables.get("recent_rebalances", pd.DataFrame())
            if not recent.empty:
                st.dataframe(recent, use_container_width=True)
            quality = report.tables.get("data_quality", pd.DataFrame())
            if not quality.empty:
                st.dataframe(quality, use_container_width=True)
        with summary_tabs[4]:
            st.json(report.best_run_summary)

        st.subheader("Monte Carlo 分析")
        if report.monte_carlo_summary:
            st.json(report.monte_carlo_summary)
            monte_carlo_band = report.chart_data.get("monte_carlo_confidence_band", pd.DataFrame())
            if not monte_carlo_band.empty:
                st.dataframe(monte_carlo_band, use_container_width=True)
        else:
            st.info("未生成 Monte Carlo 结果。")

        markdown = export_run_report_markdown(report)
        st.download_button(
            "下载 Markdown Report",
            data=markdown.encode("utf-8-sig"),
            file_name=f"{report.run_id}_report.md",
            mime="text/markdown",
        )
        st.download_button(
            "下载 Report Data JSON",
            data=json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=str).encode("utf-8-sig"),
            file_name=f"{report.run_id}_report.json",
            mime="application/json",
        )


def _render_run_metadata_editor(filtered: pd.DataFrame, run_ids: list[str]) -> None:
    with st.expander("Run Metadata 编辑", expanded=False):
        selected_run = st.selectbox("选择要编辑的 run", run_ids, key="metadata_run")
        row = filtered[filtered["run_id"].astype(str) == selected_run].iloc[0]
        title = st.text_input("Title", value=str(row.get("title") or ""), key="metadata_title")
        notes = st.text_area("Notes", value=str(row.get("notes") or ""), key="metadata_notes")
        tags = st.text_input("Tags", value=str(row.get("tags") or ""), key="metadata_tags")
        meta_cols = st.columns(2)
        favorite = meta_cols[0].checkbox("Favorite", value=bool(row.get("favorite", False)), key="metadata_favorite")
        archived = meta_cols[1].checkbox("Archived", value=bool(row.get("archived", False)), key="metadata_archived")
        if st.button("保存 Metadata"):
            update_run_metadata(
                RUNS_DIR / selected_run,
                {
                    "title": title,
                    "notes": notes,
                    "tags": parse_tags(tags),
                    "favorite": favorite,
                    "archived": archived,
                },
            )
            st.cache_data.clear()
            st.success("Metadata 已保存，刷新 Run Index 后可见。")


def _render_config_diff(run_ids: list[str]) -> None:
    with st.expander("Config Diff", expanded=False):
        if len(run_ids) < 2:
            st.info("至少需要两个 run 才能比较配置。")
            return
        diff_cols = st.columns(2)
        run_a = diff_cols[0].selectbox("Run A", run_ids, key="config_diff_a")
        run_b = diff_cols[1].selectbox("Run B", run_ids, index=1 if len(run_ids) > 1 else 0, key="config_diff_b")
        try:
            diff = diff_run_configs(RUNS_DIR, run_a, run_b)
        except Exception as exc:  # noqa: BLE001 - bad historical files should not break the page.
            st.warning(f"Config diff 生成失败：{exc}")
            return
        if diff.empty:
            st.info("两个 run 的 config 没有差异。")
        else:
            st.dataframe(diff, use_container_width=True)
        st.download_button(
            "下载 Config Diff CSV",
            data=diff.to_csv(index=False).encode("utf-8-sig"),
            file_name="config_diff.csv",
            mime="text/csv",
        )


def _render_current_vs_best(run_index: pd.DataFrame, run_ids: list[str]) -> None:
    with st.expander("Current Run vs 历史最佳", expanded=False):
        current_run = st.selectbox("当前 run", run_ids, key="best_current_run")
        metric = st.selectbox(
            "最佳指标",
            ["run_score", "total_return", "annual_return", "sharpe", "max_drawdown", "strategy_excess_return"],
            key="best_metric",
        )
        same_strategy = st.checkbox("仅同策略比较", value=False)
        exclude_archived = st.checkbox("排除归档 run", value=True)
        result = compare_current_to_best(
            run_index,
            current_run,
            metric=metric,
            same_strategy=same_strategy,
            exclude_archived=exclude_archived,
        )
        for warning in result.warnings:
            st.warning(warning)
        summary = _empty_if_none(result.summary)
        st.dataframe(summary, use_container_width=True)
        st.download_button(
            "下载 Best Run Summary CSV",
            data=summary.to_csv(index=False).encode("utf-8-sig"),
            file_name="best_run_summary.csv",
            mime="text/csv",
        )


def _render_batch_experiments(base_config: dict[str, Any]) -> None:
    st.subheader("Batch Experiments / 批量实验")
    batches_index = build_batch_index(BATCHES_DIR)
    batch_tabs = st.tabs(["Batch Launch", "历史 Batch"])

    with batch_tabs[0]:
        st.caption("当前 MVP 采用同步顺序执行，启动后页面会等待 batch 完成。")
        source = st.radio("base_config 来源", ["当前页面配置", "Config Preset", "手动 JSON"], horizontal=True)
        base_config_payload = dict(base_config)
        if source == "Config Preset":
            preset_names = list_presets(PRESETS_DIR)
            if preset_names:
                preset_name = st.selectbox("选择 preset", preset_names, key="batch_preset")
                try:
                    base_config_payload = load_preset(preset_name, PRESETS_DIR)
                except Exception as exc:  # noqa: BLE001
                    st.warning(f"Preset 读取失败：{exc}")
            else:
                st.info("暂无 preset。")
        elif source == "手动 JSON":
            raw_base = st.text_area("base_config JSON", value=json.dumps(_json_safe(base_config_payload), ensure_ascii=False, indent=2), height=260)
            try:
                base_config_payload = json.loads(raw_base or "{}")
            except json.JSONDecodeError as exc:
                st.error(f"base_config JSON 错误：{exc}")
                base_config_payload = {}

        walk_forward_mode = st.checkbox("Walk-Forward 模式", value=False)
        walk_forward_params: dict[str, Any] = {}
        if walk_forward_mode:
            wf_cols = st.columns(3)
            walk_forward_params["train_window_days"] = int(wf_cols[0].number_input("训练窗口天数", min_value=5, value=252, step=5))
            walk_forward_params["test_window_days"] = int(wf_cols[1].number_input("测试窗口天数", min_value=1, value=63, step=1))
            walk_forward_params["step_days"] = int(wf_cols[2].number_input("滚动步长天数", min_value=1, value=63, step=1))
            walk_forward_params["selection_metric"] = st.selectbox(
                "训练期选优指标",
                ["run_score", "sharpe", "sortino", "total_return", "annual_return", "max_drawdown"],
                index=0,
            )
            st.info("Walk-Forward 仍然是同步顺序执行，页面会等待训练期 batch 和样本外验证完成。")

        parameter_grid_text = st.text_area(
            "parameter_grid JSON",
            value=json.dumps(
                {
                    "strategy_params.lookback": [20, 60, 120],
                    "strategy_params.top_n": [1, 2, 3],
                    "market_rule.slippage_bps": [0, 5],
                    "portfolio_constraints.max_position_weight": [0.3, 0.5],
                },
                ensure_ascii=False,
                indent=2,
            ),
            height=220,
        )
        grid_error = None
        parameter_grid: dict[str, list[Any]] = {}
        try:
            parameter_grid = parse_parameter_grid(parameter_grid_text)
        except Exception as exc:  # noqa: BLE001
            grid_error = str(exc)
            st.error(f"parameter_grid 解析失败：{exc}")

        if parameter_grid:
            try:
                preview = parameter_grid_preview(parameter_grid)
                st.info(f"当前参数组合总数：{preview['total_runs']}")
                st.json(preview["parameter_counts"])
            except Exception as exc:  # noqa: BLE001
                st.error(f"parameter_grid 预览失败：{exc}")

        batch_cols = st.columns(3)
        batch_title = batch_cols[0].text_input("batch_title", value="", placeholder="例如：lookback grid search")
        batch_notes = batch_cols[1].text_input("batch_notes", value="", placeholder="例如：测试不同 lookback/top_n")
        batch_tags = batch_cols[2].text_input("batch_tags", value="", placeholder="例如：grid, research")

        run_batch_clicked = st.button("启动 Batch", type="primary", disabled=bool(grid_error))
        if run_batch_clicked and parameter_grid:
            progress = {
                "batch_id": "",
                "walk_forward_id": "",
                "total_runs": 0,
                "total_windows": 0,
                "completed_runs": 0,
                "completed_windows": 0,
                "failed_runs": 0,
                "current_parameter_set": {},
                "current_window": None,
                "stage": "",
                "recent_error": "",
            }
            progress_box = st.empty()
            progress_bar = st.progress(0)

            def _progress_callback(payload: dict[str, Any]) -> None:
                progress.update(payload)
                total = int(progress.get("total_runs") or progress.get("total_windows") or 0)
                total = max(total, 1)
                completed = int(progress.get("completed_runs") or progress.get("completed_windows") or 0)
                failed = int(progress.get("failed_runs") or 0)
                progress_box.write(
                    {
                        "batch_id": progress.get("batch_id"),
                        "walk_forward_id": progress.get("walk_forward_id"),
                        "total_runs": progress.get("total_runs") or progress.get("total_windows"),
                        "completed_runs": progress.get("completed_runs") or progress.get("completed_windows"),
                        "failed_runs": failed,
                        "current_parameter_set": progress.get("current_parameter_set"),
                        "current_window": progress.get("current_window"),
                        "stage": progress.get("stage"),
                        "recent_error": progress.get("recent_error"),
                    }
                )
                progress_bar.progress(min(completed / total, 1.0))

            if walk_forward_mode:
                engine = WalkForwardEngine(run_callable=run_backtest_payload, runs_dir=RUNS_DIR, batches_dir=BATCHES_DIR)
                try:
                    result = engine.run(
                        base_config=base_config_payload,
                        parameter_grid=parameter_grid,
                        train_window_days=walk_forward_params["train_window_days"],
                        test_window_days=walk_forward_params["test_window_days"],
                        step_days=walk_forward_params["step_days"],
                        selection_metric=walk_forward_params["selection_metric"],
                        batch_title=batch_title,
                        batch_notes=batch_notes,
                        batch_tags=parse_tags(batch_tags),
                        progress_callback=_progress_callback,
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Walk-Forward 启动失败：{exc}")
                else:
                    st.success(f"Walk-Forward 完成：{result.walk_forward_id}")
                    st.dataframe(result.window_summary, use_container_width=True)
                    st.json(result.combined_oos_metrics)
                    if not result.combined_oos_equity_curve.empty:
                        st.download_button(
                            "下载 walk_forward_combined_equity.csv",
                            data=result.combined_oos_equity_curve.to_csv(index=False).encode("utf-8-sig"),
                            file_name=f"{result.walk_forward_id}_combined_equity.csv",
                            mime="text/csv",
                        )
                    st.download_button(
                        "下载 walk_forward_windows.csv",
                        data=result.window_summary.to_csv(index=False).encode("utf-8-sig"),
                        file_name=f"{result.walk_forward_id}_window_summary.csv",
                        mime="text/csv",
                    )
                    if result.warnings:
                        for warning in result.warnings:
                            st.warning(warning)
            else:
                try:
                    result = run_batch(
                        base_config=base_config_payload,
                        parameter_grid=parameter_grid,
                        run_callable=run_backtest_payload,
                        runs_dir=RUNS_DIR,
                        batches_dir=BATCHES_DIR,
                        batch_title=batch_title,
                        batch_notes=batch_notes,
                        batch_tags=parse_tags(batch_tags),
                        progress_callback=_progress_callback,
                    )
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Batch 启动失败：{exc}")
                else:
                    st.success(f"Batch 完成：{result.batch_id}")
                    st.dataframe(result.summary, use_container_width=True)
                    st.download_button(
                        "下载 batch_summary.csv",
                        data=result.summary.to_csv(index=False).encode("utf-8-sig"),
                        file_name=f"{result.batch_id}_batch_summary.csv",
                        mime="text/csv",
                    )
                    if result.metadata:
                        st.json(result.metadata)
                    batch_report = build_batch_report(result.batch_id, batches_dir=BATCHES_DIR, runs_dir=RUNS_DIR)
                    st.subheader("Batch Report")
                    st.json(batch_report.result_summary)
                    st.subheader("统计可信度")
                    st.json(batch_report.statistical_credibility)
                    multiple_testing = batch_report.tables.get("multiple_testing", pd.DataFrame())
                    if not multiple_testing.empty:
                        st.dataframe(multiple_testing, use_container_width=True)
                    st.write(batch_report.key_findings)
                    st.download_button(
                        "下载 batch_report.md",
                        data=export_batch_report_markdown(batch_report).encode("utf-8-sig"),
                        file_name=f"{result.batch_id}_batch_report.md",
                        mime="text/markdown",
                    )
                    if result.metadata.get("best_run_id"):
                        st.info(f"最佳 run: {result.metadata['best_run_id']}")

    with batch_tabs[1]:
        if batches_index.empty:
            st.info(f"暂无 batch。Batch Runner 结果会保存在：{BATCHES_DIR}")
            return

        display_index = batches_index.copy()
        st.dataframe(display_index, use_container_width=True)
        st.download_button(
            "下载 Batch Index CSV",
            data=display_index.to_csv(index=False).encode("utf-8-sig"),
            file_name="batch_index.csv",
            mime="text/csv",
        )
        selected_batch = st.selectbox("选择 batch", display_index["batch_id"].astype(str).tolist())
        sort_metric = st.selectbox("排序字段", ["run_score", "sharpe", "sortino", "total_return", "max_drawdown"], index=0, key="batch_history_sort")
        parameter_name = st.text_input("参数效果分析字段", value="lookback", placeholder="例如：lookback 或 top_n", key="batch_history_param")

        try:
            raw_summary = load_batch_summary(selected_batch, BATCHES_DIR)
        except Exception as exc:  # noqa: BLE001
            st.warning(f"batch_summary 读取失败：{exc}")
            return

        comparison = compare_experiment(
            selected_batch,
            batches_dir=BATCHES_DIR,
            runs_dir=RUNS_DIR,
            sort_by=sort_metric,
            parameter_name=parameter_name.strip() or None,
        )
        for warning in comparison.warnings:
            st.warning(warning)

        st.subheader("Batch Summary")
        st.dataframe(_empty_if_none(raw_summary), use_container_width=True)
        st.subheader("Batch Metadata")
        batch_report = build_batch_report(selected_batch, batches_dir=BATCHES_DIR, runs_dir=RUNS_DIR)
        st.json(batch_report.metadata)
        st.subheader("Batch Report")
        st.write(batch_report.key_findings)
        st.json(batch_report.result_summary)
        st.subheader("统计可信度")
        st.json(batch_report.statistical_credibility)
        multiple_testing = batch_report.tables.get("multiple_testing", pd.DataFrame())
        if not multiple_testing.empty:
            st.dataframe(multiple_testing, use_container_width=True)
        st.download_button(
            "下载 batch_report.md",
            data=export_batch_report_markdown(batch_report).encode("utf-8-sig"),
            file_name=f"{selected_batch}_batch_report.md",
            mime="text/markdown",
        )
        st.download_button(
            "下载 batch_summary.csv",
            data=_empty_if_none(raw_summary).to_csv(index=False).encode("utf-8-sig"),
            file_name=f"{selected_batch}_batch_summary.csv",
            mime="text/csv",
        )

        st.subheader("Run 排名")
        st.dataframe(_empty_if_none(comparison.experiment_summary), use_container_width=True)

        st.subheader("参数敏感性热力图")
        heatmap_cols = st.columns(3)
        heatmap_x = heatmap_cols[0].text_input("X 参数", value="lookback", key="batch_heatmap_x")
        heatmap_y = heatmap_cols[1].text_input("Y 参数", value="top_n", key="batch_heatmap_y")
        heatmap_metric = heatmap_cols[2].selectbox(
            "热力图指标",
            ["run_score", "sharpe", "sortino", "total_return", "max_drawdown", "annual_return"],
            index=0,
            key="batch_heatmap_metric",
        )
        try:
            heatmap = parameter_sensitivity_heatmap(
                comparison.experiment_summary,
                heatmap_x.strip(),
                heatmap_y.strip(),
                heatmap_metric,
            )
        except Exception as exc:  # noqa: BLE001
            st.warning(f"热力图生成失败：{exc}")
            heatmap = pd.DataFrame()
        if heatmap.empty:
            st.info("当前 batch 缺少所选两个参数维度，跳过热力图。")
        else:
            st.dataframe(heatmap, use_container_width=True)
            st.download_button(
                "下载 sensitivity_heatmap.csv",
                data=heatmap.to_csv().encode("utf-8-sig"),
                file_name=f"{selected_batch}_sensitivity_heatmap.csv",
                mime="text/csv",
            )

        if not comparison.parameter_effect_summary.empty:
            st.subheader("参数效果")
            st.dataframe(comparison.parameter_effect_summary, use_container_width=True)
            st.download_button(
                "下载 parameter_effect_summary.csv",
                data=comparison.parameter_effect_summary.to_csv(index=False).encode("utf-8-sig"),
                file_name=f"{selected_batch}_parameter_effect_summary.csv",
                mime="text/csv",
            )
        else:
            st.info("当前 batch 没有可展示的参数效果表。")


def _render_system_management() -> None:
    st.subheader("System / 系统管理")
    st.caption("运维功能只做查看、手动触发和告警提示，不改变策略、回测或交易行为。")
    system_tabs = st.tabs(["运维概览", "日志查看", "调度状态", "健康检查", "通知配置", "OMS / Kill Switch", "灾备恢复"])

    with system_tabs[0]:
        _render_ops_overview()

    with system_tabs[1]:
        st.markdown("**结构化日志**")
        col_limit, col_level = st.columns([1, 1])
        with col_limit:
            log_limit = st.number_input("最近日志行数", min_value=20, max_value=2000, value=200, step=20)
        with col_level:
            level_filter = st.selectbox("最低级别", ["全部", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], index=0)
        try:
            lines = read_recent_logs(
                log_dir=LOGS_DIR,
                limit=int(log_limit),
                min_level=None if level_filter == "全部" else level_filter,
            )
            if lines:
                st.code("\n".join(lines), language="text")
            else:
                st.info(f"暂无结构化日志。日志目录：{LOGS_DIR}")
        except Exception as exc:  # noqa: BLE001
            st.error(f"读取日志失败：{exc}")

        st.markdown("**审计日志**")
        try:
            audit_events = read_recent_audit_events(limit=100)
            if audit_events:
                st.dataframe(pd.DataFrame(audit_events), use_container_width=True)
            else:
                st.info("暂无审计事件。")
        except Exception as exc:  # noqa: BLE001
            st.error(f"读取审计日志失败：{exc}")

    with system_tabs[2]:
        st.markdown("**调度状态**")
        st.caption(f"调度配置文件：{CONFIGS_DIR / 'scheduler.json'}")
        try:
            scheduler = TaskScheduler()
            scheduler_config = scheduler.load_config()
            jobs = scheduler.register_from_config(scheduler_config)
            if jobs:
                st.dataframe(pd.DataFrame([asdict(job) for job in jobs]), use_container_width=True)
            else:
                st.info("暂无启用的调度任务。")
            with st.expander("当前调度配置"):
                st.json(scheduler_config)
            if st.button("手动执行 health_check", key="system_manual_health_check"):
                st.json(scheduler.execute_now("health_check"))
        except Exception as exc:  # noqa: BLE001
            st.error(f"读取或注册调度任务失败：{exc}")

    with system_tabs[3]:
        st.markdown("**健康检查**")
        st.caption("检查 DuckDB、SQLite、数据新鲜度和本地磁盘空间。")
        if st.button("运行健康检查", type="primary", key="run_system_health_check"):
            try:
                report = HealthChecker().run()
                status_method = st.success if report.overall_status == "healthy" else st.warning
                status_method(f"总体状态：{report.overall_status}")
                st.dataframe(pd.DataFrame([item.to_dict() for item in report.items]), use_container_width=True)
            except Exception as exc:  # noqa: BLE001
                st.error(f"健康检查失败：{exc}")
        else:
            st.info("点击按钮运行一次即时健康检查。")

    with system_tabs[4]:
        st.markdown("**通知配置**")
        st.caption(f"通知配置文件：{CONFIGS_DIR / 'notifications.json'}。未配置时默认使用 Console + File 渠道。")
        try:
            notification_config = load_notification_config()
            if notification_config:
                st.json(notification_config)
            else:
                st.info("未发现通知配置，将使用默认控制台和文件通知。")
            notification_rows = read_notification_log(limit=100)
            if notification_rows:
                st.dataframe(pd.DataFrame(notification_rows), use_container_width=True)
            else:
                st.info("暂无通知日志。")
        except Exception as exc:  # noqa: BLE001
            st.error(f"读取通知配置失败：{exc}")

    with system_tabs[5]:
        st.markdown("**Kill Switch**")
        st.caption("Kill Switch 会拒绝新订单并取消未成交订单；不会自动平仓。")
        try:
            kill_switch = KillSwitch()
            state = kill_switch.to_dict()
            status_method = st.error if state.get("active") else st.success
            status_method(f"当前状态：{'ACTIVE' if state.get('active') else 'INACTIVE'}")
            st.json(state)
            col_activate, col_deactivate = st.columns(2)
            with col_activate:
                reason = st.text_input("激活原因", value="manual_emergency_stop", key="kill_switch_reason")
                if st.button("激活 Kill Switch", type="primary", key="activate_kill_switch"):
                    kill_switch.activate(reason)
                    st.warning("Kill Switch 已激活")
            with col_deactivate:
                if st.button("解除 Kill Switch", key="deactivate_kill_switch"):
                    kill_switch.deactivate(reason="manual_confirmed_from_app")
                    st.success("Kill Switch 已解除")
            st.markdown("**实时风控状态**")
            risk_state = RealTimeRiskController(kill_switch=kill_switch).status()
            st.json(risk_state.to_dict())
            st.markdown("**合规预检默认配置**")
            st.json(asdict(PreTradeConfig()))
            st.markdown("**Broker 连接状态**")
            broker = SimulatedBroker()
            st.json(
                {
                    "broker_id": broker.broker_id,
                    "connected": broker.connect(),
                    "balance": broker.get_balance().to_dict(),
                    "recent_reconciliation": "可在 Paper Trading 复盘页手动运行对账；调度任务 broker_reconciliation_check 可每日触发。",
                }
            )
            broker.disconnect()
        except Exception as exc:  # noqa: BLE001
            st.error(f"读取 OMS / Kill Switch 状态失败：{exc}")

    with system_tabs[6]:
        _render_recovery_panel()


def _render_ops_overview() -> None:
    st.markdown("**全局概览**")
    try:
        sessions = list_paper_sessions(PAPER_TRADING_DIR)
        active = sessions[sessions["status"] == "running"] if not sessions.empty and "status" in sessions.columns else pd.DataFrame()
        cols = st.columns(4)
        cols[0].metric("Active Sessions", int(len(active)))
        cols[1].metric("All Sessions", int(len(sessions)))
        kill_state = KillSwitch().to_dict()
        cols[2].metric("Kill Switch", "ACTIVE" if kill_state.get("active") else "OK")
        latest_backup = BackupManager().latest_backup()
        cols[3].metric("Latest Backup", latest_backup.get("backup_id") if latest_backup else "None")
        if not active.empty:
            st.markdown("**策略运行状态**")
            st.dataframe(active, use_container_width=True)
        positions: list[dict[str, Any]] = []
        today_orders: list[pd.DataFrame] = []
        today = date.today().strftime("%Y-%m-%d")
        for _, item in sessions.iterrows() if not sessions.empty else []:
            try:
                session = load_paper_session(str(item["session_id"]), PAPER_TRADING_DIR)
                portfolio = session.load_portfolio()
                for symbol, shares in portfolio.positions.items():
                    positions.append({"session_id": session.session_id, "symbol": symbol, "shares": shares, "asset_type": get_asset_type(symbol).value})
                if session.trades_path.exists():
                    trades = pd.read_csv(session.trades_path)
                    if "date" in trades.columns:
                        today_orders.append(trades[trades["date"].astype(str) == today])
            except Exception:
                continue
        if positions:
            frame = pd.DataFrame(positions)
            st.markdown("**持仓总览**")
            st.dataframe(frame, use_container_width=True)
            st.dataframe(frame.groupby("asset_type")["shares"].sum().reset_index(), use_container_width=True)
        if today_orders:
            orders = pd.concat(today_orders, ignore_index=True)
            st.markdown("**今日订单**")
            st.dataframe(orders, use_container_width=True)
            if "oms_status" in orders.columns:
                st.dataframe(orders["oms_status"].value_counts().reset_index(name="count"), use_container_width=True)
        error_logs = read_recent_logs(log_dir=LOGS_DIR, limit=50, min_level="ERROR")
        st.markdown("**ERROR / CRITICAL 日志摘要**")
        st.code("\n".join(error_logs[-10:]) if error_logs else "暂无 ERROR / CRITICAL 日志", language="text")
    except Exception as exc:  # noqa: BLE001
        st.error(f"运维概览加载失败：{exc}")


def _render_recovery_panel() -> None:
    st.markdown("**Checkpoint / Backup / Recovery**")
    try:
        checkpoint_manager = CheckpointManager()
        checkpoints = [item.to_dict() for item in checkpoint_manager.list_checkpoints()[:20]]
        if checkpoints:
            st.dataframe(pd.DataFrame(checkpoints), use_container_width=True)
        else:
            st.info("暂无 checkpoint。")
        latest_backup = BackupManager().latest_backup()
        st.markdown("**最近备份**")
        st.json(latest_backup or {})
        col_backup, col_cleanup, col_recover = st.columns(3)
        with col_backup:
            if st.button("一键备份", type="primary", key="system_manual_backup"):
                st.json(BackupManager().create_backup().to_dict())
        with col_cleanup:
            if st.button("清理旧 Checkpoint", key="system_checkpoint_cleanup"):
                st.success(f"已清理 {checkpoint_manager.cleanup()} 个 checkpoint")
        with col_recover:
            if st.button("运行恢复检查", key="system_recovery_check"):
                st.json(RecoveryManager().recover().to_dict())
    except Exception as exc:  # noqa: BLE001
        st.error(f"灾备面板加载失败：{exc}")


def _render_intraday_monitor(symbols: list[str] | None = None, *, key_prefix: str = "intraday") -> None:
    st.markdown("**盘中监控**")
    st.caption("盘中数据只用于监控和实时风控输入，不改变日频策略、回测或 OMS 订单流程。")
    default_symbols = symbols or list(DEFAULT_ETF_POOL)
    col_symbols, col_interval = st.columns([3, 1])
    with col_symbols:
        symbols_text = st.text_area(
            "订阅标的",
            value="\n".join(default_symbols),
            height=90,
            key=f"{key_prefix}_symbols",
        )
    with col_interval:
        interval = st.number_input("轮询间隔（秒）", min_value=5, max_value=60, value=10, step=5, key=f"{key_prefix}_interval")
    watch_symbols = _parse_symbol_text(symbols_text)
    registry = default_realtime_registry()
    provider_ids = registry.list_all()
    selected_provider = st.selectbox("实时数据 Provider", provider_ids, index=0, key=f"{key_prefix}_provider")
    provider = registry.get_provider(selected_provider, poll_interval_seconds=int(interval))
    provider.subscribe(watch_symbols)
    if st.button("刷新行情快照", key=f"{key_prefix}_refresh"):
        try:
            if hasattr(provider, "poll_once"):
                provider.poll_once(force=True)
            st.success("行情快照已刷新")
        except Exception as exc:  # noqa: BLE001
            st.warning(f"刷新行情失败：{exc}")
    snapshots = provider.get_all_snapshots()
    st.markdown("**行情快照**")
    if snapshots:
        st.dataframe(pd.DataFrame([quote.to_dict() for quote in snapshots.values()]), use_container_width=True)
    else:
        st.info("暂无行情快照。点击刷新后会通过当前 Provider 获取一次快照。")

    st.markdown("**风控状态实时输入**")
    kill_switch = KillSwitch()
    risk = RealTimeRiskController(kill_switch=kill_switch)
    st.json(risk.realtime_status())

    st.markdown("**实时持仓盈亏（Paper Trading）**")
    prices = {symbol: quote.last_price for symbol, quote in snapshots.items()}
    rows: list[dict[str, Any]] = []
    try:
        sessions = list_paper_sessions(PAPER_TRADING_DIR)
        for _, item in sessions.iterrows() if not sessions.empty else []:
            if str(item.get("status")) != "running":
                continue
            session = load_paper_session(str(item["session_id"]), PAPER_TRADING_DIR)
            portfolio = session.load_portfolio()
            avg_costs = _estimate_position_costs(session.trades_path)
            for symbol, shares in portfolio.positions.items():
                latest = prices.get(symbol)
                cost = avg_costs.get(symbol)
                pnl_amount = float(shares) * (float(latest) - float(cost)) if latest is not None and cost is not None else None
                pnl_pct = (float(latest) / float(cost) - 1.0) if latest is not None and cost not in {None, 0.0} else None
                rows.append(
                    {
                        "session_id": session.session_id,
                        "symbol": symbol,
                        "shares": float(shares),
                        "cost_price": cost,
                        "latest_price": latest,
                        "pnl_amount": pnl_amount,
                        "pnl_pct": pnl_pct,
                    }
                )
        if rows:
            st.dataframe(pd.DataFrame(rows), use_container_width=True)
        else:
            st.info("暂无 running Paper Trading 持仓或实时价格。")
    except Exception as exc:  # noqa: BLE001
        st.warning(f"读取 Paper Trading 盘中持仓失败：{exc}")


def _estimate_position_costs(trades_path: Path) -> dict[str, float]:
    if not trades_path.exists():
        return {}
    try:
        trades = pd.read_csv(trades_path)
    except Exception:
        return {}
    if trades.empty or "symbol" not in trades.columns:
        return {}
    costs: dict[str, float] = {}
    for symbol, group in trades.groupby("symbol"):
        price_column = "filled_price" if "filled_price" in group.columns else "price" if "price" in group.columns else None
        qty_column = "filled_quantity" if "filled_quantity" in group.columns else "quantity" if "quantity" in group.columns else None
        if price_column is None or qty_column is None:
            continue
        prices = pd.to_numeric(group[price_column], errors="coerce")
        quantities = pd.to_numeric(group[qty_column], errors="coerce").abs()
        weight = float(quantities.sum())
        if weight <= 0:
            continue
        costs[str(symbol)] = float((prices.fillna(0.0) * quantities).sum() / weight)
    return costs


def _render_paper_trading(
    *,
    default_strategy_id: str,
    default_symbols: list[str],
    initial_cash: float,
    commission: float,
    data_provider_id: str,
    adjust: str,
    market_rule: MarketRule,
    portfolio_constraints: PortfolioConstraintConfig,
) -> None:
    st.subheader("Paper Trading / 模拟交易")
    st.caption("日终批处理模拟交易：复用策略、风险约束和市场约束，但不接真实券商、不自动下单。")
    paper_tabs = st.tabs(["会话管理", "每日运行", "复盘展示", "OMS / 手动干预"])

    with paper_tabs[0]:
        st.markdown("**创建新 session**")
        specs = default_registry().specs()
        strategy_ids = [spec.strategy_id for spec in specs]
        default_index = strategy_ids.index(default_strategy_id) if default_strategy_id in strategy_ids else 0
        selected_strategy = st.selectbox("策略", strategy_ids, index=default_index, key="paper_create_strategy")
        symbols_text = st.text_area(
            "标的池",
            value="\n".join(default_symbols),
            height=120,
            key="paper_create_symbols",
        )
        col_cash, col_commission = st.columns(2)
        with col_cash:
            paper_cash = st.number_input("初始资金", min_value=1_000.0, value=float(initial_cash), step=10_000.0, key="paper_create_cash")
        with col_commission:
            paper_commission = st.number_input("手续费率", min_value=0.0, max_value=0.05, value=float(commission), step=0.0001, format="%.4f", key="paper_create_commission")
        broker_ids = default_broker_registry().list_all()
        selected_broker = st.selectbox("Broker Adapter", broker_ids, index=broker_ids.index("simulated") if "simulated" in broker_ids else 0, key="paper_create_broker")
        st.caption(f"当前阶段仅使用本地模拟券商：{selected_broker}")
        paper_notes = st.text_input("备注", value="", key="paper_create_notes")
        if st.button("创建 Paper Trading Session", type="primary", key="create_paper_session"):
            try:
                session = PaperTradingEngine().create_session(
                    strategy_id=selected_strategy,
                    symbols=_parse_symbol_text(symbols_text),
                    initial_capital=float(paper_cash),
                    commission=float(paper_commission),
                    start_date=date.today(),
                    data_provider_id=data_provider_id,
                    adjust=adjust,
                    market_rule=market_rule,
                    portfolio_constraints=portfolio_constraints,
                    notes=paper_notes,
                )
                st.success(f"已创建 session：{session.session_id}")
            except Exception as exc:  # noqa: BLE001
                st.error(f"创建 session 失败：{exc}")

        st.markdown("**已有 session**")
        sessions = list_paper_sessions(PAPER_TRADING_DIR)
        if sessions.empty:
            st.info("暂无 Paper Trading session。")
        else:
            st.dataframe(sessions, use_container_width=True)
            selected_session = st.selectbox("选择 session", sessions["session_id"].tolist(), key="paper_manage_session")
            col_pause, col_resume, col_stop = st.columns(3)
            try:
                session = load_paper_session(selected_session, PAPER_TRADING_DIR)
                with col_pause:
                    if st.button("暂停", key="paper_pause"):
                        session.update_status("paused")
                        st.success("已暂停")
                with col_resume:
                    if st.button("恢复", key="paper_resume"):
                        session.update_status("running")
                        st.success("已恢复")
                with col_stop:
                    if st.button("停止", key="paper_stop"):
                        session.update_status("stopped")
                        st.success("已停止")
            except Exception as exc:  # noqa: BLE001
                st.warning(f"读取 session 失败：{exc}")

    with paper_tabs[1]:
        sessions = list_paper_sessions(PAPER_TRADING_DIR)
        if sessions.empty:
            st.info("暂无可运行的 session。")
        else:
            selected_session = st.selectbox("选择运行 session", sessions["session_id"].tolist(), key="paper_run_session")
            run_date = st.date_input("运行日期", value=date.today(), key="paper_run_date")
            broker_ids = default_broker_registry().list_all()
            selected_broker = st.selectbox("Broker Adapter", broker_ids, index=broker_ids.index("simulated") if "simulated" in broker_ids else 0, key="paper_run_broker")
            if st.button("运行今日信号", type="primary", key="paper_run_today"):
                try:
                    broker = SimulatedBroker() if selected_broker == "simulated" else default_broker_registry().get_adapter(selected_broker)
                    result = PaperTradingEngine(broker_adapter=broker).run_daily(selected_session, run_date=run_date)
                    st.success(f"运行完成：{result.session_id} / {result.run_date}")
                    st.markdown("**目标权重**")
                    st.json(result.constrained_weights)
                    st.markdown("**订单列表**")
                    st.dataframe(result.orders, use_container_width=True)
                    st.markdown("**模拟成交结果**")
                    st.dataframe(result.executions, use_container_width=True)
                    st.markdown("**当前净值**")
                    st.json(result.equity_record)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"运行 Paper Trading 失败：{exc}")

    with paper_tabs[2]:
        sessions = list_paper_sessions(PAPER_TRADING_DIR)
        if sessions.empty:
            st.info("暂无可复盘的 session。")
            return
        selected_session = st.selectbox("选择复盘 session", sessions["session_id"].tolist(), key="paper_review_session")
        try:
            session = load_paper_session(selected_session, PAPER_TRADING_DIR)
            portfolio = session.load_portfolio()
            if session.equity_curve_path.exists():
                equity = pd.read_csv(session.equity_curve_path)
                st.line_chart(equity.set_index("date")["value"])
                if len(equity) >= 2:
                    report = analyze_performance(equity, session.initial_capital)
                    st.dataframe(pd.DataFrame([report.metrics]), use_container_width=True)
            else:
                st.info("暂无净值曲线。")
            st.markdown("**当前持仓**")
            st.dataframe(pd.DataFrame([{"symbol": symbol, "shares": shares} for symbol, shares in portfolio.positions.items()]), use_container_width=True)
            if session.trades_path.exists():
                st.markdown("**交易记录**")
                trades = pd.read_csv(session.trades_path)
                st.dataframe(trades, use_container_width=True)
                if "oms_status" in trades.columns:
                    st.markdown("**订单状态汇总**")
                    st.dataframe(trades["oms_status"].value_counts().reset_index(name="count"), use_container_width=True)
                st.markdown("**TCA / 执行质量摘要**")
                try:
                    tca_result = analyze_tca(trades)
                    st.json(tca_result.summary)
                    if not tca_result.by_symbol.empty:
                        st.dataframe(tca_result.by_symbol, use_container_width=True)
                except Exception as exc:  # noqa: BLE001
                    st.warning(f"TCA 计算失败：{exc}")
            st.markdown("**对账结果**")
            if st.button("运行本地模拟对账", key="paper_reconcile_session"):
                try:
                    broker = SimulatedBroker(initial_cash=portfolio.cash)
                    position_result = ReconciliationEngine().reconcile_positions(portfolio.positions, portfolio.positions)
                    balance_result = ReconciliationEngine().reconcile_balance(portfolio.cash, broker.get_balance())
                    st.json({"positions": position_result.to_dict(), "balance": balance_result.to_dict()})
                except Exception as exc:  # noqa: BLE001
                    st.warning(f"对账失败：{exc}")
            if session.daily_log_path.exists():
                st.markdown("**Daily Log**")
                st.code("\n".join(session.daily_log_path.read_text(encoding="utf-8").splitlines()[-20:]), language="json")
        except Exception as exc:  # noqa: BLE001
            st.error(f"读取复盘数据失败：{exc}")

    with paper_tabs[3]:
        st.markdown("**手动下单（OMS 沙箱）**")
        st.caption("该表单只通过 OMS 生成和预检手动订单，不接真实券商，也不自动修改 Paper session 持仓。")
        col_symbol, col_direction, col_qty, col_price = st.columns(4)
        with col_symbol:
            manual_symbol = st.text_input("标的", value=(default_symbols[0] if default_symbols else "510300"), key="paper_manual_symbol")
        with col_direction:
            manual_direction = st.selectbox("方向", ["BUY", "SELL"], key="paper_manual_direction")
        with col_qty:
            manual_qty = st.number_input("数量", min_value=0.0, value=100.0, step=100.0, key="paper_manual_quantity")
        with col_price:
            manual_price = st.number_input("价格", min_value=0.0, value=1.0, step=0.01, key="paper_manual_price")
        manual_reason = st.text_input("原因", value="manual_override", key="paper_manual_reason")
        if st.button("提交手动订单到 OMS", key="paper_submit_manual_order"):
            try:
                override = ManualOverride(OrderManager())
                order = override.manual_order(
                    symbol=manual_symbol,
                    direction=OrderDirection(manual_direction),
                    quantity=float(manual_qty),
                    price=float(manual_price),
                    reason=manual_reason,
                )
                st.success(f"OMS 订单状态：{order.status.value}")
                st.json(order.to_dict())
            except Exception as exc:  # noqa: BLE001
                st.error(f"手动订单提交失败：{exc}")


def _render_data_manager() -> None:
    st.subheader("数据管理 / Data Manager")
    data_tabs = st.tabs(["缓存管理", "CSV 数据", "数据下载", "标的池管理", "交易日历", "行业数据", "外部信号"])
    with data_tabs[0]:
        daily_cache = DailyCache()
        st.markdown("**日线增量缓存**")
        st.caption(f"SQLite · {daily_cache.size_bytes() / 1024 / 1024:.2f} MB · 历史数据长期复用")
        st.dataframe(daily_cache.summary(), hide_index=True, use_container_width=True)
        st.markdown("**研究快照 / 旧版 DuckDB 缓存**")
        _render_cache_manager()
    with data_tabs[1]:
        _render_csv_data_manager()
    with data_tabs[2]:
        _render_data_download_manager()
    with data_tabs[3]:
        _render_universe_data_manager()
    with data_tabs[4]:
        _render_trading_calendar_manager()
    with data_tabs[5]:
        _render_industry_data_manager()
    with data_tabs[6]:
        _render_external_signal_manager()


def _render_factor_analysis(
    *,
    default_symbols: list[str],
    default_start_date: date,
    default_end_date: date,
    default_provider_id: str,
    default_adjust: str,
) -> None:
    st.subheader("Factor Analysis / 因子分析")
    factor_registry = default_factor_registry()
    specs = factor_registry.specs()
    if not specs:
        st.info("暂无可用因子。")
        return

    spec_by_label = {f"{spec.name} ({spec.factor_id})": spec for spec in specs}
    selected_labels = st.multiselect(
        "选择因子",
        list(spec_by_label),
        default=[next(iter(spec_by_label))],
        key="factor_analysis_selected_factors",
    )
    selected_specs = [spec_by_label[label] for label in selected_labels]
    if not selected_specs:
        st.info("请选择至少一个因子。")
        return

    default_symbol_text = "\n".join(default_symbols or DEFAULT_ETF_POOL.keys())
    factor_cols = st.columns(2)
    symbol_text = factor_cols[0].text_area("因子标的池", value=default_symbol_text, height=140, key="factor_analysis_symbols")
    provider_options = {"自动市场路由（港美股 / A股）": "global_daily", "CSV": "csv"}
    default_provider_label = "CSV" if default_provider_id in {"csv", "csv_file"} else "自动市场路由（港美股 / A股）"
    provider_label = factor_cols[1].selectbox(
        "行情数据源",
        list(provider_options),
        index=list(provider_options).index(default_provider_label),
        key="factor_analysis_provider",
    )
    symbols = _parse_symbol_text(symbol_text)
    date_cols = st.columns(2)
    start_date = date_cols[0].date_input("分析开始日期", value=default_start_date, key="factor_analysis_start")
    end_date = date_cols[1].date_input("分析结束日期", value=default_end_date, key="factor_analysis_end")
    setting_cols = st.columns(4)
    forward_horizon = int(setting_cols[0].number_input("前瞻收益天数", min_value=1, max_value=60, value=1, step=1))
    quantile_groups = int(setting_cols[1].number_input("分层组数", min_value=2, max_value=10, value=5, step=1))
    max_lag = int(setting_cols[2].number_input("衰减最大天数", min_value=1, max_value=60, value=20, step=1))
    ic_method = setting_cols[3].selectbox("IC 方法", ["rank", "normal"], index=0)
    neutralization_label = st.selectbox(
        "因子中性化",
        ["原始", "行业", "市值", "双重"],
        index=0,
        key="factor_analysis_neutralization",
    )
    use_factor_cache = st.checkbox("缓存因子值到 DuckDB", value=True, key="factor_analysis_cache")

    factor_params: dict[str, dict[str, Any]] = {}
    with st.expander("因子参数", expanded=False):
        for spec in selected_specs:
            st.caption(f"{spec.name} / {spec.factor_id}")
            factor_params[spec.factor_id] = _render_factor_params(spec)

    run_clicked = st.button("运行因子分析", type="primary", key="run_factor_analysis")
    if not run_clicked:
        st.info("选择因子、标的和日期后运行分析。因子只使用截止日期及之前的数据。")
        return
    if not symbols:
        st.warning("请输入至少一个标的。")
        return
    if start_date >= end_date:
        st.warning("分析开始日期必须早于结束日期。")
        return

    try:
        provider = get_data_provider(provider_options[provider_label])
        prices = provider.get_history(
            symbols,
            start_date,
            end_date,
            adjust=default_adjust,
            use_cache=True,
        )
    except Exception as exc:  # noqa: BLE001
        st.error(f"行情加载失败：{exc}")
        return
    prices = {symbol: frame for symbol, frame in prices.items() if isinstance(frame, pd.DataFrame) and not frame.empty}
    if not prices:
        st.warning("没有可用于因子分析的行情数据。")
        return

    forward_returns = compute_forward_returns_from_prices(prices, horizon=forward_horizon)
    analysis_dates = forward_returns.loc[(forward_returns.index >= pd.Timestamp(start_date)) & (forward_returns.index <= pd.Timestamp(end_date))].index
    market_db = MarketDB() if use_factor_cache else None
    factor_panels: dict[str, pd.DataFrame] = {}

    for spec in selected_specs:
        try:
            factor = factor_registry.create(spec.factor_id, **factor_params.get(spec.factor_id, {}))
            panel = compute_factor_panel(
                factor,
                prices,
                analysis_dates,
                use_cache=use_factor_cache,
                market_db=market_db,
            )
        except Exception as exc:  # noqa: BLE001
            st.warning(f"{spec.name} 计算失败：{exc}")
            continue
        factor_panels[spec.factor_id] = panel

    if not factor_panels:
        st.warning("因子计算没有生成有效结果。")
        return

    neutralization_options = {"原始": "none", "行业": "industry", "市值": "market_cap", "双重": "double"}
    neutralization_method = neutralization_options[neutralization_label]
    industry_map: dict[str, str] = {}
    market_caps = pd.DataFrame()
    if neutralization_method in {"industry", "double"}:
        try:
            industry_map = IndustryProvider().get_industry_mapping()
        except Exception as exc:  # noqa: BLE001
            st.warning(f"行业映射读取失败，将按未分类处理：{exc}")
            industry_map = {}
    if neutralization_method in {"market_cap", "double"}:
        try:
            fundamentals = load_latest_fundamentals_as_of(symbols, end_date)
            if not fundamentals.empty and "market_cap" in fundamentals.columns:
                market_caps = pd.DataFrame(
                    [fundamentals.set_index("symbol")["market_cap"].reindex(symbols)],
                    index=[pd.Timestamp(end_date)],
                )
        except Exception as exc:  # noqa: BLE001
            st.warning(f"市值数据读取失败，中性化会降级处理：{exc}")

    primary_id = next(iter(factor_panels))
    primary_panel = factor_panels[primary_id]
    st.subheader(f"IC / IR：{primary_id}")
    ic_result = analyze_ic(
        primary_panel,
        forward_returns,
        method=ic_method,
        neutralization=neutralization_method,
        industry_map=industry_map,
        market_caps=market_caps,
    )
    st.dataframe(pd.DataFrame([ic_result.summary]), use_container_width=True)
    if not ic_result.ic_series.empty:
        ic_frame = ic_result.ic_series.to_frame("IC")
        ic_frame["IC 均值"] = float(ic_result.ic_series.mean())
        st.line_chart(ic_frame)
    else:
        st.info("IC 序列为空，可能是可比标的不足或前瞻收益缺失。")

    if industry_map:
        st.subheader("行业暴露")
        exposure = industry_exposure_analysis(primary_panel, industry_map)
        st.dataframe(exposure, use_container_width=True)

    st.subheader("分层回测")
    quantile_result = quantile_analysis(primary_panel, forward_returns, n_groups=quantile_groups)
    st.dataframe(quantile_result.group_returns, use_container_width=True)
    if not quantile_result.group_returns.empty:
        st.bar_chart(quantile_result.group_returns.set_index("quantile")["mean_forward_return"])
    st.write({"long_short_return": quantile_result.long_short_return, "monotonic": quantile_result.monotonic})
    for warning in quantile_result.warnings[:5]:
        st.warning(warning)

    st.subheader("因子衰减")
    decay = factor_decay(primary_panel, prices, max_lag=max_lag, method=ic_method)
    st.dataframe(decay, use_container_width=True)
    if not decay.empty:
        st.line_chart(decay.set_index("lag")["ic_mean"])

    if len(factor_panels) > 1:
        st.subheader("多因子相关性")
        correlation = factor_correlation_matrix(factor_panels)
        st.dataframe(correlation, use_container_width=True)


def _render_factor_params(spec: FactorSpec, *, key_prefix: str = "factor") -> dict[str, Any]:
    params: dict[str, Any] = {}
    for name, schema in spec.param_schema.items():
        label = schema.get("label", name)
        default = schema.get("default", spec.default_params.get(name))
        field_type = str(schema.get("type", "string")).lower()
        key = f"{key_prefix}_{spec.factor_id}_{name}"
        if field_type in {"int", "integer"}:
            params[name] = int(
                st.number_input(
                    label,
                    min_value=int(schema.get("min", 0)),
                    max_value=int(schema.get("max", 10_000)),
                    value=int(default),
                    step=int(schema.get("step", 1)),
                    key=key,
                )
            )
        elif field_type in {"float", "number"}:
            params[name] = float(
                st.number_input(
                    label,
                    min_value=float(schema.get("min", 0.0)),
                    max_value=float(schema.get("max", 1_000_000.0)),
                    value=float(default),
                    step=float(schema.get("step", 0.01)),
                    key=key,
                )
            )
        elif field_type == "select":
            options = list(schema.get("options", []))
            index = options.index(default) if default in options else 0
            params[name] = st.selectbox(label, options, index=index, key=key)
        elif field_type in {"bool", "boolean"}:
            params[name] = st.checkbox(label, value=bool(default), key=key)
        else:
            params[name] = st.text_input(label, value=str(default or ""), key=key)
    return params


def _render_strategy_sandbox(
    *,
    default_symbols: list[str],
    default_start_date: date,
    default_end_date: date,
    initial_cash: float,
    commission: float,
    data_provider_id: str,
    backtest_engine_id: str,
    adjust: str,
    market_rule: MarketRule,
    cash_policy: CashPolicy,
    portfolio_constraints: PortfolioConstraintConfig,
    benchmark_config: BenchmarkConfig,
) -> None:
    st.subheader("Strategy Sandbox / 策略沙箱")
    st.caption("沙箱底层复用 MultiFactorStrategy 和现有回测引擎，不改变撮合、风险约束或执行语义。")
    factor_registry = default_factor_registry()
    specs = factor_registry.specs()
    labels = {f"{spec.name} ({spec.factor_id})": spec for spec in specs}
    selected_labels = st.multiselect(
        "选择因子",
        list(labels),
        default=list(labels)[:2],
        key="sandbox_factor_labels",
    )
    selected_specs = [labels[label] for label in selected_labels]
    if not selected_specs:
        st.info("请选择至少一个因子。")
        return

    top_cols = st.columns(2)
    symbol_text = top_cols[0].text_area(
        "沙箱标的池",
        value="\n".join(default_symbols or DEFAULT_ETF_POOL.keys()),
        height=130,
        key="sandbox_symbols",
    )
    symbols = _parse_symbol_text(symbol_text)
    provider_options = {"自动市场路由（港美股 / A股）": "global_daily", "CSV": "csv"}
    default_provider_label = "CSV" if data_provider_id in {"csv", "csv_file"} else "自动市场路由（港美股 / A股）"
    sandbox_provider = top_cols[1].selectbox(
        "行情数据源",
        list(provider_options),
        index=list(provider_options).index(default_provider_label),
        key="sandbox_provider",
    )

    date_cols = st.columns(2)
    start_date = date_cols[0].date_input("沙箱开始日期", value=default_start_date, key="sandbox_start")
    end_date = date_cols[1].date_input("沙箱结束日期", value=default_end_date, key="sandbox_end")
    opt_cols = st.columns(4)
    optimizer = opt_cols[0].selectbox("优化方法", optimizer_ids(), index=0, key="sandbox_optimizer")
    normalization = opt_cols[1].selectbox("标准化", ["zscore", "rank"], index=0, key="sandbox_normalization")
    covariance_method = opt_cols[2].selectbox("协方差", ["sample", "ledoit_wolf"], index=0, key="sandbox_covariance")
    rebalance_frequency = opt_cols[3].selectbox("调仓周期", ["monthly", "daily"], index=0, key="sandbox_frequency")
    constraint_cols = st.columns(3)
    covariance_lookback = int(constraint_cols[0].number_input("协方差回看", min_value=5, max_value=504, value=60, step=1, key="sandbox_cov_lookback"))
    min_weight = float(constraint_cols[1].number_input("最小权重", min_value=0.0, max_value=1.0, value=0.0, step=0.01, key="sandbox_min_weight"))
    max_weight = float(constraint_cols[2].number_input("最大权重", min_value=0.0, max_value=1.0, value=1.0, step=0.01, key="sandbox_max_weight"))
    use_cache = st.checkbox("使用行情缓存", value=True, key="sandbox_use_cache")
    generate_report = st.checkbox("生成 QuantStats 报告", value=False, key="sandbox_generate_report")

    factor_weights: dict[str, float] = {}
    factor_params: dict[str, dict[str, Any]] = {}
    with st.expander("因子权重和参数", expanded=False):
        for spec in selected_specs:
            cols = st.columns([1, 3])
            factor_weights[spec.factor_id] = float(cols[0].number_input(f"{spec.factor_id} 权重", value=1.0, step=0.1, key=f"sandbox_weight_{spec.factor_id}"))
            with cols[1]:
                factor_params[spec.factor_id] = _render_factor_params(spec, key_prefix="sandbox_factor")

    strategy_params = {
        "factor_ids": ",".join(spec.factor_id for spec in selected_specs),
        "factor_weights": json.dumps(factor_weights, ensure_ascii=False),
        "factor_params": json.dumps(factor_params, ensure_ascii=False),
        "optimizer": optimizer,
        "normalization_method": normalization,
        "covariance_method": covariance_method,
        "covariance_lookback": covariance_lookback,
        "rebalance_frequency": rebalance_frequency,
        "min_weight": min_weight,
        "max_weight": max_weight,
        "long_only": True,
    }
    with st.expander("沙箱策略参数 JSON", expanded=False):
        st.json(strategy_params)

    if st.button("运行沙箱回测", type="primary", key="sandbox_run"):
        if not symbols:
            st.warning("请输入至少一个标的。")
            return
        if start_date >= end_date:
            st.warning("开始日期必须早于结束日期。")
            return
        _run_backtest(
            strategy_id="multi_factor",
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            initial_cash=initial_cash,
            commission=commission,
            use_cache=use_cache,
            generate_report=generate_report,
            strategy_params=strategy_params,
            data_provider_id=provider_options[sandbox_provider],
            backtest_engine_id=backtest_engine_id,
            adjust=adjust,
            market_rule=market_rule,
            cash_policy=cash_policy,
            portfolio_constraints=portfolio_constraints,
            benchmark_config=benchmark_config,
        )


def _render_cache_manager() -> None:
    manager = CacheManager(CACHE_DIR)
    ttl_hours = int(st.number_input("TTL 小时数", min_value=1, max_value=24 * 365, value=24, step=1))
    index = manager.build_index(ttl_hours=ttl_hours)
    st.write(
        {
            "market_db": str(manager.db_path),
            "legacy_cache_dir": str(CACHE_DIR),
            "total_versions": index.total_files,
            "total_size_bytes": index.total_size_bytes,
        }
    )
    for warning in index.warnings:
        st.warning(warning)
    frame = manager.export_index_dataframe(ttl_hours=ttl_hours)
    st.dataframe(_empty_if_none(frame), use_container_width=True)
    action_cols = st.columns(3)
    if action_cols[0].button("清理过期缓存"):
        try:
            deleted = manager.clear_expired(ttl_hours=ttl_hours)
            st.success(f"已清理 {deleted} 个过期缓存文件。")
        except Exception as exc:  # noqa: BLE001
            st.error(f"清理过期缓存失败：{exc}")
    if action_cols[1].button("清空全部缓存"):
        try:
            deleted = manager.clear_all()
            st.success(f"已清空 {deleted} 个缓存文件。")
        except Exception as exc:  # noqa: BLE001
            st.error(f"清空缓存失败：{exc}")
    st.download_button(
        "下载 cache_index.csv",
        data=_empty_if_none(frame).to_csv(index=False).encode("utf-8-sig"),
        file_name="cache_index.csv",
        mime="text/csv",
    )


def _render_csv_data_manager() -> None:
    files = list_csv_files(CSV_DATA_DIR)
    file_frame = pd.DataFrame(files)
    st.write({"csv_dir": str(CSV_DATA_DIR), "file_count": len(files)})
    st.dataframe(_empty_if_none(file_frame), use_container_width=True)

    if files:
        symbols = [row["symbol"] for row in files]
        selected_symbol = st.selectbox("选择 CSV symbol 预览", symbols)
        try:
            preview = preview_csv_file(selected_symbol, CSV_DATA_DIR, n_rows=20)
            st.dataframe(preview, use_container_width=True)
            normalized = get_data_provider("csv").get_history(
                [selected_symbol],
                pd.Timestamp("1900-01-01").date(),
                pd.Timestamp("2100-01-01").date(),
            )
            st.subheader("快速数据质量检查")
            st.dataframe(assess_market_data_quality(normalized), use_container_width=True)
        except Exception as exc:  # noqa: BLE001
            st.warning(f"CSV 预览或质量检查失败：{exc}")

    uploaded = st.file_uploader("上传 CSV 文件", type=["csv"])
    import_symbol = st.text_input("导入 symbol", value="", placeholder="例如：510300")
    overwrite = st.checkbox("覆盖已有文件", value=False)
    validation = None
    if uploaded is not None and st.button("验证 CSV"):
        try:
            validation = validate_csv_for_import(uploaded.getvalue(), import_symbol)
            _display_import_validation(validation)
        except Exception as exc:  # noqa: BLE001
            st.error(f"验证失败：{exc}")
    if uploaded is not None and st.button("导入 CSV"):
        try:
            validation = validate_csv_for_import(uploaded.getvalue(), import_symbol)
            _display_import_validation(validation)
            path = import_csv_file(uploaded.getvalue(), import_symbol, CSV_DATA_DIR, overwrite=overwrite)
            st.success(f"已导入：{path}")
        except Exception as exc:  # noqa: BLE001
            st.error(f"导入失败：{exc}")


def _render_data_download_manager() -> None:
    raw_symbols = st.text_area("下载 symbol 列表", value="\n".join(DailyCache().watchlist()), height=140)
    symbols = _parse_symbol_list(raw_symbols)
    date_cols = st.columns(2)
    start_date = date_cols[0].date_input("下载开始日期", value=completed_daily_date() - timedelta(days=364))
    end_date = date_cols[1].date_input("下载结束日期", value=completed_daily_date())
    st.selectbox("数据源", ["自动市场路由（港美股 / A股）"], index=0, disabled=True)
    use_cache = st.checkbox("使用/写入缓存", value=True, key="download_use_cache")
    if st.button("下载并缓存"):
        provider = get_data_provider("akshare")
        rows: list[dict[str, Any]] = []
        progress = st.progress(0)
        for index, symbol in enumerate(symbols, start=1):
            try:
                data = provider.get_history([symbol], start_date, end_date, adjust="qfq", use_cache=use_cache)
                rows.append({"symbol": symbol, "status": "ok", "rows": len(data[symbol]), "error": ""})
            except Exception as exc:  # noqa: BLE001
                rows.append({"symbol": symbol, "status": "error", "rows": 0, "error": str(exc)})
            progress.progress(index / max(len(symbols), 1))
        st.dataframe(pd.DataFrame(rows), use_container_width=True)


def _render_trading_calendar_manager() -> None:
    calendar = TradingCalendar()
    coverage = calendar.coverage()
    st.markdown("**交易日历**")
    st.caption("优先使用本地缓存；缓存缺失或 AKShare 获取失败时降级为内置规则推算。")
    st.json(coverage)
    today = date.today()
    is_trading = calendar.is_trading_day(today)
    status_method = st.success if is_trading else st.info
    status_method(f"今天 {today:%Y-%m-%d}：{'交易日' if is_trading else '非交易日'}")
    col_prev, col_next, col_refresh = st.columns(3)
    col_prev.metric("上一交易日", calendar.prev_trading_day(today).isoformat())
    col_next.metric("下一交易日", calendar.next_trading_day(today).isoformat())
    if col_refresh.button("刷新交易日历缓存", key="refresh_trading_calendar"):
        if calendar.refresh():
            st.success("交易日历缓存已刷新")
        else:
            st.warning("交易日历获取失败，已保留内置规则 fallback")


def _render_industry_data_manager() -> None:
    provider = IndustryProvider()
    st.markdown("**行业分类数据**")
    st.caption("行业分类用于因子中性化和归因分析；获取失败不会阻断系统，会降级为未分类。")
    cached = provider.store.load()
    latest = provider.store.latest_fetch_time()
    status_cols = st.columns(3)
    status_cols[0].metric("缓存行数", int(len(cached)))
    status_cols[1].metric("覆盖标的", int(cached["symbol"].nunique()) if not cached.empty else 0)
    status_cols[2].metric("最近更新", latest.strftime("%Y-%m-%d %H:%M") if latest else "无")
    if st.button("更新行业分类缓存", key="refresh_industry_mapping"):
        try:
            rows = provider.refresh()
            if rows:
                st.success(f"行业分类缓存已更新：{rows} 行")
            else:
                st.warning("行业分类获取失败或为空，保留现有缓存。")
        except Exception as exc:  # noqa: BLE001
            st.error(f"行业分类更新失败：{exc}")
    st.dataframe(_empty_if_none(cached), use_container_width=True)


def _render_external_signal_manager() -> None:
    store = SignalStore()
    st.markdown("**外部信号 / External Signals**")
    st.caption("外部 Agent 或文件写入的另类数据信号只作为策略/因子输入，不改变策略接口或交易执行语义。")
    query_cols = st.columns(4)
    start_date = query_cols[0].date_input("信号开始日期", value=date.today() - timedelta(days=30), key="signals_start")
    end_date = query_cols[1].date_input("信号结束日期", value=date.today(), key="signals_end")
    symbol_filter = query_cols[2].text_input("symbol", value="", key="signals_symbol_filter")
    type_filter = query_cols[3].text_input("signal_type", value="", key="signals_type_filter")
    try:
        signals = store.read_signals_range(
            start_date,
            end_date,
            symbol=symbol_filter.strip() or None,
            signal_type=type_filter.strip() or None,
        )
    except Exception as exc:  # noqa: BLE001
        st.warning(f"信号读取失败：{exc}")
        signals = pd.DataFrame()
    st.dataframe(_empty_if_none(signals), use_container_width=True)
    if st.button("从 data/signals 导入 JSON/CSV", key="ingest_external_signals"):
        try:
            count = FileSignalIngester(store=store).ingest_all()
            st.success(f"已导入外部信号：{count} 条")
        except Exception as exc:  # noqa: BLE001
            st.error(f"外部信号导入失败：{exc}")


def _render_universe_data_manager() -> None:
    st.write({"registry_path": str(UNIVERSE_REGISTRY_PATH), "corporate_action_db": str(CorporateActionLog().db_path)})

    registry_warning = None
    try:
        registry = load_universe_registry()
    except Exception as exc:  # noqa: BLE001
        registry_warning = f"标的池 registry 读取失败：{exc}"
        registry = pd.DataFrame()
    if registry_warning:
        st.warning(registry_warning)
    st.subheader("标的池 registry")
    st.dataframe(_empty_if_none(registry), use_container_width=True)
    st.download_button(
        "下载 universe_registry.json",
        data=json.dumps(registry.to_dict(orient="records"), ensure_ascii=False, indent=2, default=str).encode("utf-8-sig"),
        file_name="universe_registry.json",
        mime="application/json",
    )

    with st.form("universe_registry_form"):
        form_cols = st.columns(3)
        symbol = form_cols[0].text_input("symbol", value="", placeholder="例如：510300")
        exchange = form_cols[1].text_input("exchange", value="", placeholder="例如：SSE / SZSE")
        status = form_cols[2].selectbox("status", ["active", "delisted", "suspended"], index=0)
        date_cols = st.columns(2)
        list_date = date_cols[0].text_input("list_date", value="", placeholder="YYYY-MM-DD")
        delist_date = date_cols[1].text_input("delist_date", value="", placeholder="YYYY-MM-DD")
        meta_cols = st.columns(2)
        average_volume = meta_cols[0].number_input("average_volume", min_value=0.0, value=0.0, step=1000.0)
        max_suspension_days = meta_cols[1].number_input("max_suspension_days", min_value=0, value=20, step=1)
        notes = st.text_input("notes", value="", placeholder="备注")
        submitted = st.form_submit_button("保存/更新标的记录")
    if submitted:
        try:
            record = {
                "symbol": symbol,
                "exchange": exchange,
                "list_date": list_date or None,
                "delist_date": delist_date or None,
                "average_volume": float(average_volume) if average_volume else None,
                "max_suspension_days": int(max_suspension_days) if max_suspension_days else None,
                "notes": notes,
                "status": status,
            }
            upsert_universe_registry_record(record)
            st.success(f"已保存标的记录：{symbol}")
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(f"保存标的记录失败：{exc}")

    delete_cols = st.columns([3, 1])
    delete_symbol = delete_cols[0].text_input("删除 symbol", value="", placeholder="例如：510300", key="universe_delete_symbol")
    if delete_cols[1].button("删除记录"):
        try:
            deleted = delete_universe_registry_record(delete_symbol)
            st.success(f"已删除 {deleted} 条标的记录：{delete_symbol}")
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(f"删除标的记录失败：{exc}")

    st.subheader("公司行为记录")
    try:
        action_log = CorporateActionLog()
        actions = action_log.list_actions()
    except Exception as exc:  # noqa: BLE001
        st.warning(f"公司行为日志读取失败：{exc}")
        actions = pd.DataFrame()
        action_log = None
    st.dataframe(_empty_if_none(actions), use_container_width=True)
    if not actions.empty:
        st.download_button(
            "下载 corporate_actions.csv",
            data=actions.to_csv(index=False).encode("utf-8-sig"),
            file_name="corporate_actions.csv",
            mime="text/csv",
        )

    with st.form("corporate_action_form"):
        action_cols = st.columns(3)
        action_symbol = action_cols[0].text_input("action symbol", value="", placeholder="例如：510300")
        action_type = action_cols[1].selectbox("action_type", ["dividend", "split", "merge", "rename", "other"], index=0)
        ex_date = action_cols[2].text_input("ex_date", value="", placeholder="YYYY-MM-DD")
        detail_text = st.text_area("detail JSON", value="{}", height=120)
        action_submitted = st.form_submit_button("添加公司行为")
    if action_submitted:
        if action_log is None:
            st.error("公司行为日志不可用，无法写入。")
            return
        try:
            detail = json.loads(detail_text or "{}") if detail_text.strip() else {}
        except json.JSONDecodeError as exc:
            st.error(f"detail JSON 错误：{exc}")
            return
        try:
            action_log.add_action(action_symbol, action_type, ex_date, detail)
            st.success(f"已添加公司行为：{action_symbol} {action_type}")
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(f"添加公司行为失败：{exc}")


def _display_import_validation(validation: Any) -> None:
    if validation.valid:
        st.success(f"CSV 验证通过：{validation.symbol}，{validation.row_count} 行。")
    else:
        st.error(f"CSV 验证失败：{'; '.join(validation.errors)}")
    if validation.warnings:
        for warning in validation.warnings:
            st.warning(warning)
    st.write({"columns": validation.columns, "row_count": validation.row_count})
    if not validation.preview.empty:
        st.dataframe(validation.preview, use_container_width=True)


def _render_preset_loader() -> dict[str, Any]:
    with st.expander("Config Presets / 配置预设", expanded=False):
        preset_names = list_presets(PRESETS_DIR)
        if not preset_names:
            st.info("暂无可用 preset。")
            return {}
        selected = st.selectbox("选择 preset", ["不加载", *preset_names])
        if selected == "不加载":
            return {}
        try:
            preset = load_preset(selected, PRESETS_DIR)
        except Exception as exc:  # noqa: BLE001 - bad preset should not break app import or page render.
            st.warning(f"Preset 读取失败：{exc}")
            return {}
        validation = validate_preset(preset)
        for warning in validation.warnings:
            st.warning(warning)
        if not validation.valid:
            st.warning(f"Preset 缺少字段：{', '.join(validation.missing_fields)}")
        st.caption("已加载到当前控件默认值。")
        with st.expander("查看 preset JSON", expanded=False):
            st.json(preset)
        if st.button("删除所选 preset"):
            if delete_preset(selected, PRESETS_DIR):
                st.success("Preset 已删除。")
                st.cache_data.clear()
            else:
                st.warning("内置 preset 不能删除，或文件不存在。")
        return preset
    return {}


def _render_preset_saver(
    *,
    strategy_id: str,
    symbols: list[str],
    start_date: date,
    end_date: date,
    initial_cash: float,
    commission: float,
    strategy_params: dict[str, Any],
    data_provider_id: str,
    benchmark_config: BenchmarkConfig,
    market_rule: MarketRule,
    cash_policy: CashPolicy,
    portfolio_constraints: PortfolioConstraintConfig,
    universe_mode: str,
    universe_config: dict[str, Any],
) -> None:
    with st.expander("保存当前配置为 preset", expanded=False):
        preset_name = st.text_input("Preset 名称", value="", placeholder="例如：my_research_baseline")
        if st.button("保存 Preset"):
            if not preset_name.strip():
                st.warning("请输入 preset 名称。")
                return
            config = {
                "strategy_id": strategy_id,
                "symbols": symbols,
                "start_date": str(start_date),
                "end_date": str(end_date),
                "initial_cash": initial_cash,
                "commission": commission,
                "strategy_params": strategy_params,
                "market_rules": _json_safe(market_rule),
                "cash_policy": _json_safe(cash_policy),
                "risk_constraints": _json_safe(portfolio_constraints),
                "benchmark_config": _json_safe(benchmark_config),
                "data_provider": data_provider_id,
                "universe_mode": universe_mode,
                "universe_config": _json_safe(universe_config),
            }
            try:
                path = save_preset(preset_name, config, PRESETS_DIR)
            except Exception as exc:  # noqa: BLE001
                st.warning(f"Preset 保存失败：{exc}")
                return
            st.success(f"Preset 已保存：{path}")


def _current_base_config(
    *,
    strategy_id: str,
    symbols: list[str],
    start_date: date,
    end_date: date,
    initial_cash: float,
    commission: float,
    use_cache: bool,
    generate_report: bool,
    strategy_params: dict[str, Any],
    data_provider_id: str,
    backtest_engine_id: str,
    adjust: str,
    market_rule: MarketRule,
    cash_policy: CashPolicy,
    portfolio_constraints: PortfolioConstraintConfig,
    benchmark_config: BenchmarkConfig,
    universe_mode: str,
    universe_config: dict[str, Any],
) -> dict[str, Any]:
    return {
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
        "generate_report": generate_report,
        "strategy_params": strategy_params,
        "market_rule": market_rule,
        "cash_policy": cash_policy,
        "portfolio_constraints": portfolio_constraints,
        "benchmark": benchmark_config,
        "universe_mode": universe_mode,
        "universe_config": universe_config,
    }


@st.cache_data(show_spinner=False)
def _cached_run_index(base_dir: str):
    return build_run_index(Path(base_dir))


def _render_strategy_selector(specs: list[StrategySpec], preferred_strategy_id: Any = None) -> StrategySpec:
    labels = [f"{spec.name} ({spec.strategy_id})" for spec in specs]
    preferred = str(preferred_strategy_id or "")
    index = next((i for i, spec in enumerate(specs) if spec.strategy_id == preferred), 0)
    selected_label = st.selectbox("策略", labels, index=index)
    return specs[labels.index(selected_label)]


def _render_data_provider_selector(default_provider_id: str) -> str:
    provider_options = {"自动市场路由（港美股 / A股）": "global_daily", "CSV": "csv"}
    default_label = "CSV" if default_provider_id in {"csv", "csv_file"} else "自动市场路由（港美股 / A股）"
    selected_label = st.selectbox(
        "数据源",
        list(provider_options),
        index=list(provider_options).index(default_label),
    )
    if provider_options[selected_label] == "csv":
        st.caption(f"CSV 默认目录：{CSV_DATA_DIR}")
        if not CSV_DATA_DIR.exists():
            st.warning("CSV 数据目录不存在，请先创建 data/csv/ 并放入 {symbol}.csv 文件。")
    return provider_options[selected_label]


def _render_symbol_input(default_symbols: Any = None) -> list[str]:
    if isinstance(default_symbols, list) and default_symbols:
        default_text = "\n".join(str(symbol) for symbol in default_symbols)
    else:
        watchlist = DailyCache().watchlist()
        label = st.selectbox("回测市场", ["美股", "港股", "A股"])
        market = {"美股": "US", "港股": "HK", "A股": "CN"}[label]
        default_text = "\n".join(f"{symbol}  {name}" for symbol, name in watchlist.items() if market_for_symbol(symbol) == market)
    raw_text = st.text_area("自选标的池", value=default_text, height=160)
    return _parse_symbol_text(raw_text)


def _parse_symbol_text(raw_text: str) -> list[str]:
    symbols: list[str] = []
    for line in raw_text.replace(",", "\n").splitlines():
        token = line.strip().split()
        if token:
            symbols.append(token[0].strip())
    return list(dict.fromkeys(symbols))


def _asset_type_distribution(symbols: list[str]) -> dict[str, int]:
    distribution: dict[str, int] = {}
    for symbol in symbols:
        asset_type = get_asset_type(symbol).value
        distribution[asset_type] = distribution.get(asset_type, 0) + 1
    return distribution


def _asset_type_override_from_label(label: str) -> str:
    mapping = {
        "自动检测": "auto",
        "统一按 ETF": AssetType.ETF.value,
        "统一按股票": AssetType.STOCK.value,
        "统一按指数": AssetType.INDEX.value,
    }
    return mapping.get(label, "auto")


def _render_universe_settings(
    symbols: list[str],
    preset_universe_mode: Any = None,
    preset_universe_config: Any = None,
) -> tuple[str, dict[str, Any]]:
    preset_config = preset_universe_config if isinstance(preset_universe_config, dict) else {}
    preset_filters = preset_config.get("filters") if isinstance(preset_config.get("filters"), dict) else {}
    preset_records = preset_config.get("records") if isinstance(preset_config.get("records"), list) else None
    options = ["手动输入", "UniverseProvider"]
    default_mode = "UniverseProvider" if str(preset_universe_mode or "").strip().lower() in {"universe", "universeprovider", "universe_provider", "dynamic"} else "手动输入"
    with st.expander("标的池模式", expanded=False):
        selected_mode = st.selectbox("标的池模式", options, index=options.index(default_mode))
        if selected_mode == "手动输入":
            st.caption("手动模式下，策略只使用左侧输入的标的列表。")
            return "manual", {}

        st.caption("UniverseProvider 会在手动标的池之上叠加退市、上市日期、成交量和停牌过滤。")
        try:
            registry = pd.DataFrame(preset_records) if preset_records else load_universe_registry()
        except Exception as exc:  # noqa: BLE001
            st.warning(f"标的池 registry 读取失败：{exc}")
            registry = pd.DataFrame()
        st.write({"registry_path": str(UNIVERSE_REGISTRY_PATH), "symbol_count": len(registry)})
        st.dataframe(_empty_if_none(registry), use_container_width=True)

        filter_cols = st.columns(2)
        exchange = filter_cols[0].text_input("交易所过滤", value=str(preset_filters.get("exchange") or ""))
        min_average_volume = filter_cols[1].number_input(
            "最小日均成交量",
            min_value=0.0,
            value=float(preset_filters.get("min_average_volume") or 0.0),
            step=1000.0,
        )
        date_cols = st.columns(2)
        listed_after = date_cols[0].text_input("上市日期下限", value=str(preset_filters.get("listed_after") or ""), placeholder="YYYY-MM-DD")
        listed_before = date_cols[1].text_input("上市日期上限", value=str(preset_filters.get("listed_before") or ""), placeholder="YYYY-MM-DD")
        max_suspension_days = st.number_input(
            "最大停牌超期天数",
            min_value=1,
            max_value=250,
            value=int(preset_filters.get("max_suspension_days") or 20),
            step=1,
        )
        include_registry_records = st.checkbox("将 registry 记录写入本次配置", value=True)
        universe_config = {
            "name": str(preset_config.get("name") or "universe_provider"),
            "filters": {
                "exchange": exchange.strip() or None,
                "listed_after": listed_after.strip() or None,
                "listed_before": listed_before.strip() or None,
                "min_average_volume": float(min_average_volume) if min_average_volume else None,
                "max_suspension_days": int(max_suspension_days),
            },
            "records": registry.to_dict(orient="records") if include_registry_records and not registry.empty else [],
            "base_symbols": list(dict.fromkeys(symbols)),
        }
        return "universe_provider", universe_config


def _render_strategy_params(spec: StrategySpec, preset_params: Any = None) -> dict[str, Any]:
    params: dict[str, Any] = {}
    defaults = spec.default_params
    preset_values = preset_params if isinstance(preset_params, dict) else {}
    for name, schema in spec.param_schema.items():
        label = schema.get("label", name)
        default = preset_values.get(name, schema.get("default", defaults.get(name)))
        field_type = schema.get("type", "string")
        key = f"{spec.strategy_id}_{name}"

        if field_type == "integer":
            params[name] = int(
                st.number_input(
                    label,
                    min_value=int(schema.get("min", 0)),
                    max_value=int(schema.get("max", 10_000)),
                    value=int(default),
                    step=int(schema.get("step", 1)),
                    key=key,
                )
            )
        elif field_type == "number":
            params[name] = float(
                st.number_input(
                    label,
                    min_value=float(schema.get("min", 0.0)),
                    max_value=float(schema.get("max", 1_000_000.0)),
                    value=float(default),
                    step=float(schema.get("step", 0.01)),
                    key=key,
                )
            )
        elif field_type == "select":
            options = list(schema.get("options", []))
            index = options.index(default) if default in options else 0
            params[name] = st.selectbox(label, options, index=index, key=key)
        elif field_type == "boolean":
            params[name] = st.checkbox(label, value=bool(default), key=key)
        else:
            params[name] = st.text_input(label, value=str(default), key=key)
    return params


def _render_execution_settings(default_rule: MarketRule, symbols: list[str] | None = None) -> tuple[MarketRule, CashPolicy]:
    if any(market_for_symbol(s) in {"HK", "US"} for s in (symbols or [])):
        currencies = sorted({currency_for_symbol(s) for s in symbols})
        st.caption("港美股研究模式 · 本币计价 " + "/".join(currencies))
        st.caption("使用设定佣金；暂不模拟港股每手、当地税费与结算约束。跨币种组合需分开回测。")
        return MarketRule(enable_market_constraints=False), CashPolicy()
    with st.expander("真实交易约束", expanded=False):
        enabled = st.checkbox("启用真实交易约束", value=default_rule.enable_market_constraints)
        asset_mode = st.selectbox(
            "资产类型",
            ["自动检测", "统一按 ETF", "统一按股票", "统一按指数"],
            index=0,
            help="自动检测会按每个标的代码应用 ETF/股票/指数规则；指数不可交易，只适合作 benchmark。",
        )
        distribution = _asset_type_distribution(symbols or [])
        if distribution:
            st.caption("标的池资产类型分布：" + ", ".join(f"{key}: {value}" for key, value in distribution.items()))
        fee_profile = get_asset_profile("600000" if asset_mode == "统一按股票" else "510300")
        st.caption(
            "默认费率参考："
            f"资产={fee_profile.asset_type.value}, 最低佣金={fee_profile.default_fee_schedule.min_commission}, "
            f"印花税={fee_profile.default_fee_schedule.stamp_tax_rate:.4f}, "
            f"过户费={fee_profile.default_fee_schedule.transfer_fee_rate:.5f}"
        )
        cash_buffer_pct = st.number_input(
            "现金缓冲比例",
            min_value=0.0,
            max_value=1.0,
            value=0.01,
            step=0.01,
            format="%.2f",
        )
        fee_model = st.selectbox("费用模型", ["standard_cn", "legacy_commission_only"], index=0)
        fee_cols = st.columns(3)
        min_commission = fee_cols[0].number_input("最低佣金", min_value=0.0, value=float(default_rule.min_commission), step=1.0)
        stamp_tax_rate = fee_cols[1].number_input("印花税率", min_value=0.0, value=float(default_rule.stamp_tax_rate), step=0.0001, format="%.4f")
        transfer_fee_rate = fee_cols[2].number_input("过户费率", min_value=0.0, value=float(default_rule.transfer_fee_rate), step=0.00001, format="%.5f")
        etf_min_commission = st.number_input("ETF 最低佣金", min_value=0.0, value=float(default_rule.etf_min_commission), step=1.0)
        slippage_model = st.selectbox("滑点模型", ["fixed_bps", "sqrt_impact"], index=0)
        slippage_bps = st.number_input("固定/兜底滑点 bps", min_value=0.0, value=float(default_rule.slippage_bps), step=1.0)
        impact_coefficient = st.number_input("市场冲击系数", min_value=0.0, value=float(default_rule.impact_coefficient), step=0.1)
        max_volume_participation = st.number_input(
            "最大成交量参与率",
            min_value=0.0,
            max_value=1.0,
            value=float(default_rule.max_volume_participation),
            step=0.01,
            format="%.2f",
        )
        allow_partial_fill = st.checkbox("允许部分成交", value=default_rule.allow_partial_fill)
        lot_size = st.number_input("最小交易单位", min_value=1, value=int(default_rule.lot_size), step=100)
        price_limit_pct = st.number_input(
            "默认涨跌幅比例",
            min_value=0.0,
            max_value=1.0,
            value=float(default_rule.price_limit_pct),
            step=0.01,
            format="%.2f",
        )
    market_rule = MarketRule(
        asset_type_override=_asset_type_override_from_label(asset_mode),
        price_limit_pct=float(price_limit_pct),
        lot_size=int(lot_size),
        max_volume_participation=float(max_volume_participation),
        allow_partial_fill=bool(allow_partial_fill),
        enable_market_constraints=bool(enabled),
        enable_limit_check=bool(enabled),
        enable_suspension_check=bool(enabled),
        enable_slippage=bool(enabled and (slippage_bps > 0 or slippage_model == "sqrt_impact")),
        enable_volume_limit=bool(enabled),
        fee_model=str(fee_model),
        min_commission=float(min_commission) if fee_model == "standard_cn" else 0.0,
        etf_min_commission=float(etf_min_commission) if fee_model == "standard_cn" else 0.0,
        stamp_tax_rate=float(stamp_tax_rate) if fee_model == "standard_cn" else 0.0,
        transfer_fee_rate=float(transfer_fee_rate) if fee_model == "standard_cn" else 0.0,
        slippage_model=str(slippage_model),
        slippage_bps=float(slippage_bps),
        impact_coefficient=float(impact_coefficient),
    )
    return market_rule, CashPolicy(cash_buffer_pct=float(cash_buffer_pct))


def _render_portfolio_constraints() -> PortfolioConstraintConfig:
    with st.expander("组合风险约束", expanded=False):
        enabled = st.checkbox("启用组合约束", value=False)
        max_position_weight = st.number_input(
            "最大单标权重",
            min_value=0.0,
            max_value=1.0,
            value=0.5,
            step=0.05,
            format="%.2f",
        )
        min_cash_weight = st.number_input(
            "最小现金比例",
            min_value=0.0,
            max_value=1.0,
            value=0.02,
            step=0.01,
            format="%.2f",
        )
        enable_turnover_limit = st.checkbox("启用最大单次换手", value=False)
        max_turnover = st.number_input(
            "最大单次换手",
            min_value=0.0,
            max_value=1.0,
            value=1.0,
            step=0.05,
            format="%.2f",
            disabled=not enable_turnover_limit,
        )
        buy_blacklist_text = st.text_input("禁买列表", value="", placeholder="例如：510300,518880")
        sell_blacklist_text = st.text_input("禁卖列表", value="", placeholder="例如：510500")
        enable_drawdown_control = st.checkbox("启用回撤风控", value=False)
        max_drawdown_limit = st.number_input(
            "最大回撤阈值",
            min_value=0.0,
            max_value=1.0,
            value=0.15,
            step=0.01,
            format="%.2f",
            disabled=not enable_drawdown_control,
        )
        drawdown_risk_target_weight = st.number_input(
            "回撤后目标风险仓位",
            min_value=0.0,
            max_value=1.0,
            value=0.5,
            step=0.05,
            format="%.2f",
            disabled=not enable_drawdown_control,
        )
    return PortfolioConstraintConfig(
        enabled=bool(enabled),
        max_position_weight=float(max_position_weight),
        min_cash_weight=float(min_cash_weight),
        max_turnover_per_rebalance=float(max_turnover) if enable_turnover_limit else None,
        buy_blacklist=_parse_symbol_list(buy_blacklist_text),
        sell_blacklist=_parse_symbol_list(sell_blacklist_text),
        enable_drawdown_control=bool(enable_drawdown_control),
        max_drawdown_limit=float(max_drawdown_limit),
        drawdown_risk_target_weight=float(drawdown_risk_target_weight),
    )


def _render_benchmark_settings() -> BenchmarkConfig:
    with st.expander("Benchmark 对比", expanded=False):
        enabled = st.checkbox("启用 Benchmark", value=False)
        benchmark_type = st.selectbox(
            "Benchmark 类型",
            ["none", "buy_and_hold_symbol", "equal_weight_universe"],
            index=1,
            disabled=not enabled,
        )
        symbol = st.text_input("Benchmark 标的", value="510300", disabled=not enabled or benchmark_type != "buy_and_hold_symbol")
    return BenchmarkConfig(
        enabled=bool(enabled and benchmark_type != "none"),
        benchmark_type=benchmark_type if enabled else "none",
        symbol=symbol.strip() or "510300",
    )


def _parse_symbol_list(raw_text: str) -> list[str]:
    symbols: list[str] = []
    for token in raw_text.replace("，", ",").replace("\n", ",").split(","):
        symbol = token.strip()
        if symbol:
            symbols.append(symbol)
    return list(dict.fromkeys(symbols))


def _run_backtest(
    *,
    strategy_id: str,
    symbols: list[str],
    start_date: date,
    end_date: date,
    initial_cash: float,
    commission: float,
    use_cache: bool,
    generate_report: bool,
    strategy_params: dict[str, Any],
    data_provider_id: str,
    backtest_engine_id: str,
    adjust: str,
    market_rule: MarketRule | None = None,
    cash_policy: CashPolicy | None = None,
    portfolio_constraints: PortfolioConstraintConfig | None = None,
    benchmark_config: BenchmarkConfig | None = None,
    universe_mode: str = "manual",
    universe_config: dict[str, Any] | None = None,
) -> None:
    registry = default_registry()
    provider = get_data_provider(data_provider_id)
    engine = get_backtest_engine(backtest_engine_id)
    strategy = registry.create(strategy_id)

    with st.status("正在获取数据并运行回测...", expanded=True) as status:
        st.write(f"获取 {data_provider_id} 行情数据")
        market_data = provider.get_history(
            symbols=symbols,
            start_date=start_date,
            end_date=end_date,
            adjust=adjust,
            use_cache=use_cache,
        )
        data_quality = assess_market_data_quality(market_data)
        if not data_quality.empty and (data_quality["status"] == "error").any():
            status.update(label="数据质量检查失败", state="error")
            st.error("数据质量检查发现严重错误，请先修复行情数据。")
            st.dataframe(data_quality, use_container_width=True)
            return

        try:
            universe_provider = build_universe_provider(
                universe_mode=universe_mode,
                base_symbols=symbols,
                universe_config=universe_config or {},
            )
        except Exception as exc:  # noqa: BLE001
            universe_provider = None
            universe_warnings = [f"universe_provider_unavailable:{exc}"]
        else:
            universe_warnings = build_survivorship_warnings(
                symbols,
                start_date,
                end_date,
                universe_provider,
                market_data=market_data,
            )
        corporate_action_warnings = build_corporate_action_warnings(symbols, start_date, end_date)
        for warning in [*universe_warnings, *corporate_action_warnings]:
            st.warning(warning)

        st.write("运行 Backtrader 回测")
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
        st.write("计算绩效指标")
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
        benchmark_report = analyze_benchmark(
            strategy_equity_curve=result.equity_curve,
            market_data=market_data,
            initial_cash=initial_cash,
            symbols=symbols,
            config=benchmark_config or BenchmarkConfig(),
        )
        status.update(label="回测完成", state="complete")

    run_config = {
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
        "benchmark": benchmark_config or BenchmarkConfig(),
        "universe_mode": universe_mode,
        "universe_config": universe_config or {},
        "universe_warnings": universe_warnings,
        "corporate_action_warnings": corporate_action_warnings,
    }
    _render_result(result, report, audit, benchmark_report, data_quality, run_config)


def _render_result(
    result: Any,
    report: Any,
    audit: pd.DataFrame,
    benchmark_report: Any,
    data_quality: pd.DataFrame,
    run_config: dict[str, Any],
) -> None:
    metrics = report.metrics
    columns = st.columns(4)
    columns[0].metric("期初资金", f"{metrics['initial_cash']:,.2f}")
    columns[1].metric("期末资金", f"{metrics['final_value']:,.2f}")
    columns[2].metric("总收益率", f"{metrics['total_return']:.2%}")
    columns[3].metric("最大回撤", f"{metrics['max_drawdown']:.2%}")

    columns = st.columns(4)
    columns[0].metric("年化收益率", f"{metrics['annual_return']:.2%}")
    columns[1].metric("年化波动率", f"{metrics['annual_volatility']:.2%}")
    columns[2].metric("夏普比率", f"{metrics['sharpe']:.2f}")
    columns[3].metric("Calmar 比率", f"{metrics['calmar']:.2f}")

    columns = st.columns(4)
    columns[0].metric("Sortino 比率", _format_number(metrics.get("sortino")))
    columns[1].metric("月度胜率", _format_pct(metrics.get("monthly_win_rate")))
    columns[2].metric("盈亏比", _format_number(metrics.get("payoff_ratio")))
    columns[3].metric("Profit Factor", _format_number(metrics.get("profit_factor")))

    monte_carlo_key = _monte_carlo_state_key(result, metrics)
    monte_carlo_result = st.session_state.get(monte_carlo_key)
    mc_cols = st.columns(2)
    if mc_cols[0].button("Monte Carlo 模拟", key=f"{monte_carlo_key}_button"):
        try:
            simulator = MonteCarloSimulator(simulations=1000, confidence_level=0.95, seed=42)
            monte_carlo_result = simulator.simulate(
                report.returns,
                initial_value=float(metrics.get("initial_cash") or 1.0),
            )
            st.session_state[monte_carlo_key] = monte_carlo_result
            st.success("Monte Carlo 模拟完成。")
        except Exception as exc:  # noqa: BLE001
            st.error(f"Monte Carlo 模拟失败：{exc}")
    if monte_carlo_result is not None:
        st.subheader("Monte Carlo 分析")
        st.json(monte_carlo_result.summary)
        st.dataframe(monte_carlo_result.confidence_band, use_container_width=True)
        if not monte_carlo_result.return_distribution.empty:
            st.dataframe(monte_carlo_result.return_distribution.head(), use_container_width=True)

    for warning in report.warnings:
        st.warning(warning)
    for warning in benchmark_report.warnings:
        st.warning(warning)

    tab_curve, tab_records, tab_quality, tab_benchmark, tab_audit, tab_export = st.tabs(
        ["图表", "记录", "数据质量", "Benchmark", "调仓复盘", "导出"]
    )
    with tab_curve:
        st.plotly_chart(plot_equity_curve(report.equity), use_container_width=True)
        st.plotly_chart(plot_drawdown_curve(report.drawdown), use_container_width=True)
        st.plotly_chart(plot_monthly_returns(report.monthly_returns), use_container_width=True)

    with tab_records:
        st.subheader("调仓记录")
        st.dataframe(_empty_if_none(result.rebalances), use_container_width=True)
        st.subheader("订单和成交")
        st.dataframe(_empty_if_none(result.orders), use_container_width=True)
        st.subheader("交易统计摘要")
        trade_stats = {key: metrics.get(key) for key in _trade_stat_keys() if key in metrics}
        st.dataframe(pd.DataFrame([trade_stats]), use_container_width=True)
        st.subheader("交易记录")
        st.dataframe(_empty_if_none(result.trades), use_container_width=True)
        st.subheader("当前持仓")
        st.dataframe(_empty_if_none(result.positions), use_container_width=True)
        st.subheader("持仓历史")
        st.dataframe(_empty_if_none(result.position_history), use_container_width=True)

    with tab_quality:
        st.subheader("数据质量")
        st.dataframe(_empty_if_none(data_quality), use_container_width=True)

    with tab_benchmark:
        st.subheader("Benchmark 对比")
        if benchmark_report.equity_curve.empty:
            st.info("未启用 Benchmark，或 Benchmark 数据无法生成。")
        else:
            benchmark_metrics = benchmark_report.metrics
            columns = st.columns(4)
            columns[0].metric("Benchmark 总收益", f"{benchmark_metrics['benchmark_total_return']:.2%}")
            columns[1].metric("Benchmark 年化", f"{benchmark_metrics['benchmark_annual_return']:.2%}")
            columns[2].metric("Benchmark 最大回撤", f"{benchmark_metrics['benchmark_max_drawdown']:.2%}")
            columns[3].metric("策略超额收益", f"{benchmark_metrics['strategy_excess_return']:.2%}")
            comparison = benchmark_report.equity_curve.copy()
            comparison["date"] = pd.to_datetime(comparison["date"])
            st.plotly_chart(
                plot_equity_comparison(
                    comparison.set_index("date")["strategy_value"],
                    comparison.set_index("date")["benchmark_value"],
                ),
                use_container_width=True,
            )
            st.plotly_chart(
                plot_excess_return_curve(comparison.set_index("date")["excess_return"]),
                use_container_width=True,
            )
            st.dataframe(benchmark_report.equity_curve, use_container_width=True)

    with tab_audit:
        st.subheader("调仓复盘 / Rebalance Audit")
        audit_frame = _empty_if_none(audit)
        st.dataframe(audit_frame, use_container_width=True)
        if not audit.empty:
            labels = [f"{row.rebalance_id} | {row.signal_date}" for row in audit.itertuples()]
            selected_label = st.selectbox("选择一次调仓查看详情", labels)
            selected = audit.iloc[labels.index(selected_label)]
            st.write(selected["human_readable_summary"])
            detail_columns = st.columns(2)
            with detail_columns[0]:
                st.json(
                    {
                        "raw_target_weights": selected["raw_target_weights"],
                        "constrained_target_weights": selected["constrained_target_weights"],
                        "risk_adjustments": selected["risk_adjustments"],
                        "planned_sells": selected["planned_sells"],
                        "planned_buys": selected["planned_buys"],
                    }
                )
            with detail_columns[1]:
                st.json(
                    {
                        "executed_buys": selected["executed_buys"],
                        "executed_sells": selected["executed_sells"],
                        "rejected_orders": selected["rejected_orders"],
                        "cash_changes": {
                            "cash_before": selected["cash_before"],
                            "cash_after_sell_phase": selected["cash_after_sell_phase"],
                            "cash_after_buy_phase": selected["cash_after_buy_phase"],
                            "available_cash_for_buys": selected["available_cash_for_buys"],
                            "cash_buffer": selected["cash_buffer"],
                        },
                        "target_weight_gap": selected["target_weight_gap"],
                        "post_rebalance_snapshot_date": selected["post_rebalance_snapshot_date"],
                        "final_weights_at_snapshot": selected["final_weights_at_snapshot"],
                    }
                )

    with tab_export:
        st.download_button(
            "下载净值曲线 CSV",
            data=result.equity_curve.to_csv(index=False).encode("utf-8-sig"),
            file_name="equity_curve.csv",
            mime="text/csv",
        )
        st.download_button(
            "下载持仓历史 CSV",
            data=_empty_if_none(result.position_history).to_csv(index=False).encode("utf-8-sig"),
            file_name="position_history.csv",
            mime="text/csv",
        )
        st.download_button(
            "下载调仓记录 CSV",
            data=_empty_if_none(result.rebalances).to_csv(index=False).encode("utf-8-sig"),
            file_name="rebalances.csv",
            mime="text/csv",
        )
        st.download_button(
            "下载订单记录 CSV",
            data=_empty_if_none(result.orders).to_csv(index=False).encode("utf-8-sig"),
            file_name="orders.csv",
            mime="text/csv",
        )
        st.download_button(
            "下载调仓复盘 CSV",
            data=_empty_if_none(audit).to_csv(index=False).encode("utf-8-sig"),
            file_name="rebalance_audit.csv",
            mime="text/csv",
        )
        if not benchmark_report.equity_curve.empty:
            st.download_button(
                "下载 Benchmark CSV",
                data=benchmark_report.equity_curve.to_csv(index=False).encode("utf-8-sig"),
                file_name="benchmark.csv",
                mime="text/csv",
            )
        if st.button("导出本次回测结果", type="primary"):
            try:
                run_dir = export_backtest_run(
                    base_dir=RUNS_DIR,
                    strategy_id=result.strategy_id,
                    config=run_config,
                    result=result,
                    performance_summary=report.metrics,
                    benchmark=benchmark_report.equity_curve,
                    rebalance_audit=audit,
                    data_quality=data_quality,
                    report_path=report.quantstats_report_path,
                )
                if monte_carlo_result is not None:
                    _persist_monte_carlo_artifacts(run_dir, monte_carlo_result)
                st.success(f"已导出到：{run_dir}")
            except Exception as exc:  # noqa: BLE001 - export should not affect the backtest display.
                st.error(f"导出失败：{exc}")
        if report.quantstats_report_path and Path(report.quantstats_report_path).exists():
            st.download_button(
                "下载 QuantStats HTML 报告",
                data=Path(report.quantstats_report_path).read_bytes(),
                file_name=Path(report.quantstats_report_path).name,
                mime="text/html",
            )


def _empty_if_none(frame: pd.DataFrame | None) -> pd.DataFrame:
    return frame if frame is not None and not frame.empty else pd.DataFrame()


def _date_from_preset(value: Any, fallback: date) -> date:
    if value in {None, ""}:
        return fallback
    try:
        return pd.Timestamp(value).date()
    except Exception:
        return fallback


def _json_safe(value: Any) -> Any:
    if is_dataclass(value):
        return _json_safe(asdict(value))
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def _trade_stat_keys() -> list[str]:
    return [
        "total_trade_count",
        "buy_order_count",
        "sell_order_count",
        "closed_trade_count",
        "successful_trade_count",
        "failed_trade_count",
        "trade_win_rate",
        "average_win",
        "average_loss",
        "payoff_ratio",
        "max_single_win",
        "max_single_loss",
        "average_holding_days",
        "total_commission",
        "total_stamp_tax",
        "total_transfer_fee",
        "total_fee",
        "profit_factor",
    ]


def _monte_carlo_state_key(result: Any, metrics: dict[str, Any]) -> str:
    equity_end = metrics.get("equity_end_date") or metrics.get("equity_rows") or metrics.get("final_value")
    return f"monte_carlo_{getattr(result, 'strategy_id', 'run')}_{equity_end}"


def _persist_monte_carlo_artifacts(run_dir: Path, monte_carlo_result: Any) -> None:
    payload = monte_carlo_result.to_dict() if hasattr(monte_carlo_result, "to_dict") else {}
    if not payload:
        return
    (run_dir / "monte_carlo_summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _format_pct(value: Any) -> str:
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return "N/A"
    return f"{float(numeric):.2%}"


def _format_number(value: Any) -> str:
    numeric = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    if pd.isna(numeric):
        return "N/A"
    return f"{float(numeric):.2f}"


if __name__ == "__main__":
    main()
