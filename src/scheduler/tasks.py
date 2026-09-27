from __future__ import annotations

from datetime import date
from time import perf_counter
from typing import Any, Callable

import pandas as pd

from src.config import DEFAULT_ETF_POOL, PAPER_TRADING_DIR, RUNS_DIR
from src.data import TradingCalendar, get_data_provider
from src.logging import get_logger
from src.notifications import NotificationManager
from src.scheduler.health import HealthChecker


logger = get_logger(__name__)


def run_task(task_name: str, func: Callable[..., Any], **kwargs: Any) -> dict[str, Any]:
    started = perf_counter()
    try:
        result = func(**kwargs)
    except Exception as exc:  # noqa: BLE001
        elapsed = perf_counter() - started
        logger.exception("task_failed name=%s elapsed=%.3fs error=%s", task_name, elapsed, exc)
        NotificationManager().send("CRITICAL", f"任务失败: {task_name}", str(exc))
        payload = {"task_name": task_name, "status": "error", "elapsed_seconds": elapsed, "error": str(exc)}
        _checkpoint_task_result(payload)
        return payload
    elapsed = perf_counter() - started
    logger.info("task_completed name=%s elapsed=%.3fs", task_name, elapsed)
    payload = {"task_name": task_name, "status": "ok", "elapsed_seconds": elapsed, "result": result}
    _checkpoint_task_result(payload)
    return payload


def daily_data_update(
    symbols: list[str] | None = None,
    start_date: str | date | None = None,
    end_date: str | date | None = None,
    provider_id: str = "akshare",
    adjust: str = "qfq",
) -> dict[str, Any]:
    from src.data.daily_cache import DailyCache
    from src.market.instruments import completed_market_date, market_for_symbol

    symbol_list = list(DailyCache().watchlist()) if symbols is None else symbols
    if not symbol_list:
        return {"symbols": [], "rows": {}}
    if all(market_for_symbol(s) == "CN" for s in symbol_list) and not _is_task_trading_day(end_date or date.today()):
        return _skip_non_trading_day("daily_data_update", end_date or date.today())
    provider = get_data_provider(provider_id)
    rows = {}
    for symbol in symbol_list:
        end = min(pd.Timestamp(end_date).date(), completed_market_date(symbol)) if end_date else completed_market_date(symbol)
        start = pd.Timestamp(start_date or (pd.Timestamp(end) - pd.Timedelta(days=364))).date()
        data = provider.get_history([symbol], start, end, adjust=adjust, use_cache=True)
        rows[symbol] = int(len(data[symbol]))
    return {"symbols": symbol_list, "rows": rows}


def daily_signal_compute(strategy_id: str = "monthly_momentum_rotation", symbols: list[str] | None = None) -> dict[str, Any]:
    if not _is_task_trading_day(date.today()):
        return _skip_non_trading_day("daily_signal_compute", date.today())
    from src.strategies import default_registry

    registry = default_registry()
    strategy = registry.create(strategy_id)
    return {"strategy_id": strategy.spec.strategy_id, "symbols": symbols or list(DEFAULT_ETF_POOL), "status": "ready"}


def daily_report(runs_dir: str | None = None, limit: int = 5) -> dict[str, Any]:
    from src.analysis import build_run_index

    index = build_run_index(runs_dir or RUNS_DIR).index
    return {"run_count": int(len(index)), "latest_runs": index.head(int(limit)).get("run_id", pd.Series(dtype=str)).tolist() if not index.empty else []}


def health_check(**kwargs: Any) -> dict[str, Any]:
    report = HealthChecker(**kwargs).run()
    if report.overall_status != "healthy":
        NotificationManager().send("WARNING", "健康检查异常", report.overall_status)
    return report.to_dict()


def paper_trading_daily_run(sessions_dir: str | None = None, run_date: str | date | None = None) -> dict[str, Any]:
    from src.paper_trading import PaperTradingEngine

    target_date = run_date or date.today()
    if not _is_task_trading_day(target_date):
        return _skip_non_trading_day("paper_trading_daily_run", target_date)
    engine = PaperTradingEngine(sessions_dir=sessions_dir or PAPER_TRADING_DIR)
    results = engine.run_all_active(run_date=run_date)
    return {
        "sessions_run": len(results),
        "sessions": [result.session_id for result in results],
        "dates": [result.run_date for result in results],
    }


def paper_trading_decay_check(sessions_dir: str | None = None, window: int = 60) -> dict[str, Any]:
    if not _is_task_trading_day(date.today()):
        return _skip_non_trading_day("paper_trading_decay_check", date.today())
    from src.analysis import DecayMonitor
    from src.paper_trading import list_paper_sessions, load_paper_session

    root = sessions_dir or PAPER_TRADING_DIR
    sessions = list_paper_sessions(root)
    monitor = DecayMonitor(window=window)
    rows: list[dict[str, Any]] = []
    for _, item in sessions.iterrows():
        session = load_paper_session(str(item["session_id"]), root)
        if not session.equity_curve_path.exists():
            continue
        equity = pd.read_csv(session.equity_curve_path)
        report = monitor.evaluate(equity, send_notifications=True)
        rows.append({"session_id": session.session_id, "alert_count": len(report.alerts), **report.metrics})
    return {"sessions_checked": len(rows), "results": rows}


def broker_reconciliation_check(sessions_dir: str | None = None) -> dict[str, Any]:
    if not _is_task_trading_day(date.today()):
        return _skip_non_trading_day("broker_reconciliation_check", date.today())
    from src.broker import ReconciliationEngine, SimulatedBroker
    from src.paper_trading import list_paper_sessions, load_paper_session

    root = sessions_dir or PAPER_TRADING_DIR
    sessions = list_paper_sessions(root)
    engine = ReconciliationEngine()
    rows: list[dict[str, Any]] = []
    for _, item in sessions.iterrows():
        session = load_paper_session(str(item["session_id"]), root)
        portfolio = session.load_portfolio()
        broker = SimulatedBroker(initial_cash=portfolio.cash)
        broker_positions = {
            symbol: shares
            for symbol, shares in portfolio.positions.items()
        }
        position_result = engine.reconcile_positions(portfolio.positions, broker_positions)
        balance_result = engine.reconcile_balance(portfolio.cash, broker.get_balance())
        rows.append({"session_id": session.session_id, "status": engine.build_report(position_result, balance_result)["status"]})
    return {"sessions_checked": len(rows), "results": rows}


def daily_backup() -> dict[str, Any]:
    from src.recovery import BackupManager

    return BackupManager().create_backup().to_dict()


def checkpoint_cleanup(keep: int = 30) -> dict[str, Any]:
    from src.recovery import CheckpointManager

    removed = CheckpointManager(retention=keep).cleanup(keep=keep)
    return {"removed": removed, "keep": int(keep)}


def backup_cleanup(keep: int = 7) -> dict[str, Any]:
    from src.recovery import BackupManager

    removed = BackupManager(retention_days=keep).cleanup_old_backups(keep=keep)
    return {"removed": removed, "keep": int(keep)}


def intraday_bar_cleanup(retention_days: int = 30) -> dict[str, Any]:
    from src.data.db import MarketDB

    removed = MarketDB().delete_old_intraday_bars(retention_days=retention_days)
    return {"removed": removed, "retention_days": int(retention_days)}


def _is_task_trading_day(value: str | date) -> bool:
    return TradingCalendar(auto_fetch=False).is_trading_day(value)


def _skip_non_trading_day(task_name: str, value: str | date) -> dict[str, Any]:
    day = pd.Timestamp(value).strftime("%Y-%m-%d")
    logger.info("task_skipped_non_trading_day name=%s date=%s", task_name, day)
    return {"skipped": True, "reason": "non_trading_day", "date": day}


def _checkpoint_task_result(payload: dict[str, Any]) -> None:
    try:
        from src.recovery import CheckpointManager

        CheckpointManager().write_checkpoint("scheduler", payload)
    except Exception:
        return


TASK_REGISTRY: dict[str, Callable[..., Any]] = {
    "daily_data_update": daily_data_update,
    "daily_signal_compute": daily_signal_compute,
    "daily_report": daily_report,
    "health_check": health_check,
    "paper_trading_daily_run": paper_trading_daily_run,
    "paper_trading_decay_check": paper_trading_decay_check,
    "broker_reconciliation_check": broker_reconciliation_check,
    "daily_backup": daily_backup,
    "checkpoint_cleanup": checkpoint_cleanup,
    "backup_cleanup": backup_cleanup,
    "intraday_bar_cleanup": intraday_bar_cleanup,
}
