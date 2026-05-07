from src.analysis.performance import PerformanceReport, analyze_performance
from src.analysis.benchmark import BenchmarkConfig, BenchmarkReport, analyze_benchmark
from src.analysis.batch_report import (
    BatchReport,
    BatchReportBuilder,
    build_batch_index,
    build_batch_report,
    export_batch_report_markdown,
)
from src.analysis.attribution import AttributionResult, brinson_attribution, industry_brinson_attribution
from src.analysis.best_run import BestRunResult, compare_current_to_best
from src.analysis.capacity import CapacityResult, estimate_strategy_capacity
from src.analysis.config_diff import diff_configs, diff_run_configs
from src.analysis.experiment_comparison import (
    ExperimentComparisonResult,
    build_parameter_effect_summary,
    compare_experiment,
    list_batches,
    load_batch_summary,
)
from src.analysis.decay_monitor import DecayAlert, DecayMonitor, DecayReport
from src.analysis.factor_analysis import (
    ICAnalysisResult,
    QuantileAnalysisResult,
    analyze_ic,
    compute_factor_panel,
    compute_forward_returns_from_prices,
    compute_ic_series,
    factor_correlation_matrix,
    factor_decay,
    industry_exposure_analysis,
    neutralize_factor_panel,
    quantile_analysis,
    summarize_ic,
)
from src.analysis.monte_carlo import MonteCarloResult, MonteCarloSimulator
from src.analysis.multiple_testing import (
    bonferroni_correction,
    build_multiple_testing_frame,
    deflated_sharpe_ratio,
    estimate_sharpe_p_values,
    fdr_correction,
)
from src.analysis.overfitting import OverfitDetector, OverfitResult
from src.analysis.rebalance_audit import RebalanceAuditBuilder, build_rebalance_audit
from src.analysis.run_exporter import export_backtest_run
from src.analysis.run_index import RunIndexResult, RunMetadata, RunRepository, build_run_index
from src.analysis.run_comparison import RunComparisonBuilder, RunComparisonResult, compare_runs
from src.analysis.run_report import RunReport, RunReportBuilder, build_run_report, export_run_report_markdown
from src.analysis.trade_stats import calculate_trade_stats
from src.analysis.tca import TCAAnalyzer, TCAResult, analyze_tca
from src.analysis.sample_split import (
    SampleComparisonReport,
    SampleSplit,
    compare_train_test_performance,
    train_test_split_by_cutoff,
    train_test_split_by_date,
)
from src.analysis.sensitivity import parameter_sensitivity_heatmap
from src.analysis.scenario import ScenarioAnalyzer, ScenarioResult
from src.analysis.statistical_tests import StatisticalTestResult, bootstrap_significance, strategy_significance_test
from src.analysis.walk_forward import WalkForwardEngine, WalkForwardResult, WalkForwardWindowResult
from src.analysis.db import RunsDB, ensure_runs_db, load_runs_frame, upsert_run_record, upsert_batch_record
from src.analysis.run_metadata import (
    RunMetadataBundle,
    RunMetadataRecord,
    format_tags,
    get_default_metadata,
    load_run_metadata,
    parse_tags,
    save_run_metadata,
    update_run_metadata,
)

__all__ = [
    "BenchmarkConfig",
    "BenchmarkReport",
    "BatchReport",
    "BatchReportBuilder",
    "AttributionResult",
    "BestRunResult",
    "CapacityResult",
    "DecayAlert",
    "DecayMonitor",
    "DecayReport",
    "ExperimentComparisonResult",
    "ICAnalysisResult",
    "MonteCarloResult",
    "MonteCarloSimulator",
    "PerformanceReport",
    "QuantileAnalysisResult",
    "OverfitDetector",
    "OverfitResult",
    "RebalanceAuditBuilder",
    "RunComparisonBuilder",
    "RunComparisonResult",
    "RunIndexResult",
    "RunReport",
    "RunReportBuilder",
    "RunsDB",
    "StatisticalTestResult",
    "TCAAnalyzer",
    "TCAResult",
    "RunMetadataBundle",
    "RunMetadataRecord",
    "RunMetadata",
    "RunRepository",
    "ScenarioAnalyzer",
    "ScenarioResult",
    "SampleComparisonReport",
    "SampleSplit",
    "WalkForwardEngine",
    "WalkForwardResult",
    "WalkForwardWindowResult",
    "analyze_benchmark",
    "analyze_ic",
    "analyze_performance",
    "analyze_tca",
    "bonferroni_correction",
    "bootstrap_significance",
    "brinson_attribution",
    "industry_brinson_attribution",
    "build_parameter_effect_summary",
    "build_rebalance_audit",
    "build_batch_index",
    "build_batch_report",
    "build_multiple_testing_frame",
    "build_run_report",
    "build_run_index",
    "compute_factor_panel",
    "compute_forward_returns_from_prices",
    "compute_ic_series",
    "compare_current_to_best",
    "compare_experiment",
    "compare_train_test_performance",
    "compare_runs",
    "calculate_trade_stats",
    "ensure_runs_db",
    "diff_configs",
    "diff_run_configs",
    "deflated_sharpe_ratio",
    "export_backtest_run",
    "export_batch_report_markdown",
    "export_run_report_markdown",
    "factor_correlation_matrix",
    "factor_decay",
    "industry_exposure_analysis",
    "neutralize_factor_panel",
    "estimate_sharpe_p_values",
    "estimate_strategy_capacity",
    "fdr_correction",
    "format_tags",
    "get_default_metadata",
    "load_run_metadata",
    "list_batches",
    "load_batch_summary",
    "load_runs_frame",
    "parse_tags",
    "parameter_sensitivity_heatmap",
    "quantile_analysis",
    "train_test_split_by_cutoff",
    "train_test_split_by_date",
    "save_run_metadata",
    "strategy_significance_test",
    "update_run_metadata",
    "upsert_batch_record",
    "upsert_run_record",
    "summarize_ic",
]
