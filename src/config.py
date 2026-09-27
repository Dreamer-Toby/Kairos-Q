from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import warnings

from src.market.rules import MarketRule


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"
CALENDAR_DIR = DATA_DIR / "calendar"
CACHE_DIR = DATA_DIR / "cache"
CSV_DATA_DIR = DATA_DIR / "csv"
SIGNALS_DIR = DATA_DIR / "signals"
MARKET_DB_PATH = DATA_DIR / "market.duckdb"
CHECKPOINTS_DIR = DATA_DIR / "checkpoints"
BACKUPS_DIR = DATA_DIR / "backups"
RESULTS_DIR = PROJECT_ROOT / "results"
REPORTS_DIR = RESULTS_DIR / "reports"
FIGURES_DIR = RESULTS_DIR / "figures"
RUNS_DIR = RESULTS_DIR / "runs"
RUNS_DB_PATH = RESULTS_DIR / "runs.sqlite"
BATCHES_DIR = RESULTS_DIR / "batches"
PAPER_TRADING_DIR = RESULTS_DIR / "paper_trading"
OMS_DIR = RESULTS_DIR / "oms"
LOGS_DIR = PROJECT_ROOT / "logs"
AUDIT_LOGS_DIR = LOGS_DIR / "audit"
CONFIGS_DIR = PROJECT_ROOT / "configs"
PRESETS_DIR = CONFIGS_DIR / "presets"
UNIVERSE_DIR = CONFIGS_DIR / "universe"

DEFAULT_ETF_POOL: dict[str, str] = {
    "510300": "沪深300ETF",
    "510500": "中证500ETF",
    "159915": "创业板ETF",
    "513100": "纳指ETF",
    "518880": "黄金ETF",
    "511010": "国债ETF",
}


DEFAULT_WATCHLIST: dict[str, str] = {
    "00700.HK": "腾讯控股",
    "09988.HK": "阿里巴巴",
    "AAPL": "苹果",
    "MSFT": "微软",
    "NVDA": "英伟达",
    "SPY": "标普500ETF",
}


@dataclass(frozen=True)
class AppDefaults:
    initial_cash: float = 1_000_000.0
    commission: float = 0.0003
    data_adjust: str = "qfq"
    data_frequency: str = "daily"
    data_provider: str = "global_daily"
    backtest_engine: str = "backtrader"
    market_rule: MarketRule = MarketRule()


def ensure_project_dirs() -> None:
    """Create runtime directories used by cache, reports and figures."""
    for path in (
        DATA_DIR,
        CALENDAR_DIR,
        CACHE_DIR,
        CSV_DATA_DIR,
        SIGNALS_DIR,
        CHECKPOINTS_DIR,
        BACKUPS_DIR,
        RESULTS_DIR,
        REPORTS_DIR,
        FIGURES_DIR,
        RUNS_DIR,
        BATCHES_DIR,
        PAPER_TRADING_DIR,
        OMS_DIR,
        LOGS_DIR,
        AUDIT_LOGS_DIR,
        CONFIGS_DIR,
        PRESETS_DIR,
        UNIVERSE_DIR,
    ):
        path.mkdir(parents=True, exist_ok=True)
    try:
        from src.data.db import MarketDB

        db_was_missing = not MARKET_DB_PATH.exists()
        market_db = MarketDB(MARKET_DB_PATH)
        market_db.ensure_schema()
        if db_was_missing:
            market_db.migrate_legacy_cache_files(CACHE_DIR)
    except Exception as exc:  # noqa: BLE001 - database is an acceleration layer, not a startup blocker.
        warnings.warn(f"初始化 DuckDB 行情缓存失败，将使用文件回退: {exc}", RuntimeWarning, stacklevel=2)
    try:
        from src.data.corporate_actions import CorporateActionLog

        CorporateActionLog().ensure_schema()
    except Exception as exc:  # noqa: BLE001
        warnings.warn(f"初始化公司行为日志失败，将使用文件回退: {exc}", RuntimeWarning, stacklevel=2)
    try:
        from src.analysis.db import RunsDB

        RunsDB(RUNS_DB_PATH).ensure_schema()
    except Exception as exc:  # noqa: BLE001
        warnings.warn(f"初始化 SQLite run 索引失败，将使用文件回退: {exc}", RuntimeWarning, stacklevel=2)
    try:
        from src.recovery import RecoveryManager

        RecoveryManager().recover()
    except Exception as exc:  # noqa: BLE001
        warnings.warn(f"灾备恢复检查失败: {exc}", RuntimeWarning, stacklevel=2)
