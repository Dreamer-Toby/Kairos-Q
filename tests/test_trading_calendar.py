from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from src.data.calendar import ExchangeCalendar, TradingCalendar
from src.market.asset_type import is_t1_sell_blocked
from src.paper_trading import PaperTradingEngine, create_paper_session
from src.scheduler import tasks as task_module


def test_calendar_reads_local_cache_first(tmp_path) -> None:
    cache = tmp_path / "sse_calendar.csv"
    cache.write_text("trade_date\n2024-01-02\n2024-01-03\n", encoding="utf-8")
    calendar = TradingCalendar(cache_path=cache, auto_fetch=False)

    assert calendar.is_trading_day("2024-01-02")
    assert not calendar.is_trading_day("2024-01-06")
    assert calendar.coverage()["trading_days"] == 2


def test_calendar_refresh_writes_cache(tmp_path) -> None:
    cache = tmp_path / "sse_calendar.csv"
    calendar = TradingCalendar(cache_path=cache, fetch_fn=lambda: pd.DataFrame({"trade_date": ["2024-01-02", "2024-01-03"]}))

    assert calendar.refresh()

    assert cache.exists()
    assert "2024-01-02" in cache.read_text(encoding="utf-8")


def test_calendar_fetch_failure_falls_back_to_rules(tmp_path) -> None:
    def _broken() -> pd.DataFrame:
        raise RuntimeError("down")

    calendar = TradingCalendar(cache_path=tmp_path / "missing.csv", fetch_fn=_broken)

    with pytest.warns(RuntimeWarning):
        assert calendar.is_trading_day("2024-01-02")


def test_calendar_identifies_weekend_and_known_holiday() -> None:
    calendar = TradingCalendar(auto_fetch=False)

    assert calendar.is_trading_day("2024-01-02")
    assert not calendar.is_trading_day("2024-01-06")
    assert not calendar.is_trading_day("2024-10-01")


def test_calendar_next_previous_and_count() -> None:
    calendar = TradingCalendar(auto_fetch=False)

    assert calendar.next_trading_day("2024-01-05") == date(2024, 1, 8)
    assert calendar.prev_trading_day("2024-01-08") == date(2024, 1, 5)
    assert calendar.trading_days_between("2024-01-05", "2024-01-08") == [date(2024, 1, 5), date(2024, 1, 8)]
    assert calendar.trading_days_count("2024-01-05", "2024-01-08") == 2


def test_calendar_trading_hours() -> None:
    calendar = TradingCalendar(auto_fetch=False)

    assert calendar.is_trading_hour(datetime(2024, 1, 2, 9, 30))
    assert calendar.is_trading_hour(datetime(2024, 1, 2, 14, 59))
    assert not calendar.is_trading_hour(datetime(2024, 1, 2, 12, 0))
    assert not calendar.is_trading_hour(datetime(2024, 1, 6, 10, 0))


def test_exchange_calendar_enum_reserved_values() -> None:
    assert ExchangeCalendar.SSE.value == "SSE"
    assert ExchangeCalendar.NYSE.value == "NYSE"


def test_t1_sell_blocked_uses_next_trading_day_for_weekend() -> None:
    last_buy_dates = {"600000": "2024-01-05"}

    assert is_t1_sell_blocked(symbol="600000", execution_date="2024-01-05", last_buy_dates=last_buy_dates)
    assert is_t1_sell_blocked(symbol="600000", execution_date="2024-01-06", last_buy_dates=last_buy_dates)
    assert not is_t1_sell_blocked(symbol="600000", execution_date="2024-01-08", last_buy_dates=last_buy_dates)


def test_t1_sell_blocked_uses_next_trading_day_for_holiday() -> None:
    last_buy_dates = {"600000": "2024-09-14"}

    assert is_t1_sell_blocked(symbol="600000", execution_date="2024-09-17", last_buy_dates=last_buy_dates)
    assert not is_t1_sell_blocked(symbol="600000", execution_date="2024-09-18", last_buy_dates=last_buy_dates)


def test_etf_t0_not_blocked_by_calendar() -> None:
    assert not is_t1_sell_blocked(symbol="510300", execution_date="2024-01-05", last_buy_dates={"510300": "2024-01-05"})


def test_scheduler_data_update_skips_non_trading_day(monkeypatch) -> None:
    called = False

    class DummyProvider:
        def get_history(self, *args, **kwargs):
            nonlocal called
            called = True
            return {}

    monkeypatch.setattr(task_module, "get_data_provider", lambda provider_id: DummyProvider())

    result = task_module.daily_data_update(symbols=["510300"], end_date="2024-01-06")

    assert result["skipped"] is True
    assert result["reason"] == "non_trading_day"
    assert called is False


def test_scheduler_paper_trading_skips_non_trading_day() -> None:
    result = task_module.paper_trading_daily_run(sessions_dir="missing", run_date="2024-01-06")

    assert result["skipped"] is True
    assert result["reason"] == "non_trading_day"


def test_scheduler_data_update_runs_on_trading_day(monkeypatch) -> None:
    class DummyProvider:
        def get_history(self, symbols, start_date, end_date, *, adjust="qfq", use_cache=True):
            return {symbol: pd.DataFrame({"close": [1.0]}) for symbol in symbols}

    monkeypatch.setattr(task_module, "get_data_provider", lambda provider_id: DummyProvider())

    result = task_module.daily_data_update(symbols=["510300"], start_date="2024-01-02", end_date="2024-01-02")

    assert result["rows"] == {"510300": 1}


def test_paper_trading_engine_skips_non_trading_day(tmp_path) -> None:
    session = create_paper_session(
        strategy_id="static_target",
        symbols=["AAA"],
        initial_capital=10_000,
        root_dir=tmp_path,
        session_id="session_1",
    )

    result = PaperTradingEngine(sessions_dir=tmp_path).run_daily(session, run_date="2024-01-06")

    assert result.warnings == ["non_trading_day"]
    assert result.orders.empty


def test_calendar_coverage_without_cache_is_safe(tmp_path) -> None:
    calendar = TradingCalendar(cache_path=tmp_path / "missing.csv", auto_fetch=False)

    coverage = calendar.coverage()

    assert coverage["has_cache"] is False
    assert coverage["trading_days"] == 0
