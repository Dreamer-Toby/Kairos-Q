from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from enum import Enum
from pathlib import Path
from typing import Callable
import warnings

import pandas as pd

from src.config import CALENDAR_DIR
from src.logging import get_logger


logger = get_logger(__name__)


class ExchangeCalendar(str, Enum):
    SSE = "SSE"
    SZSE = "SZSE"
    HKEX = "HKEX"
    NYSE = "NYSE"


@dataclass
class TradingCalendar:
    exchange: ExchangeCalendar | str = ExchangeCalendar.SSE
    cache_path: Path | str | None = None
    fetch_fn: Callable[[], pd.DataFrame] | None = None
    cache_ttl_days: int = 365
    auto_fetch: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.exchange, ExchangeCalendar):
            self.exchange = self.exchange
        else:
            self.exchange = ExchangeCalendar(str(self.exchange).upper())
        if self.exchange not in {ExchangeCalendar.SSE, ExchangeCalendar.SZSE}:
            logger.warning("exchange_calendar_not_implemented exchange=%s fallback=sse_rules", self.exchange.value)
        if self.cache_path is None:
            filename = "sse_calendar.csv" if self.exchange != ExchangeCalendar.SZSE else "szse_calendar.csv"
            self.cache_path = CALENDAR_DIR / filename
        else:
            self.cache_path = Path(self.cache_path)
        self._cached_dates: set[date] | None = None
        self._coverage: tuple[date, date] | None = None

    def is_trading_day(self, value: date | datetime | str | pd.Timestamp) -> bool:
        target = _to_date(value)
        cached = self._get_cached_dates()
        if cached and self._coverage and self._coverage[0] <= target <= self._coverage[1]:
            return target in cached
        return _is_rule_trading_day(target)

    def next_trading_day(self, value: date | datetime | str | pd.Timestamp, n: int = 1) -> date:
        if int(n) <= 0:
            return _to_date(value)
        current = _to_date(value)
        found = 0
        while found < int(n):
            current += timedelta(days=1)
            if self.is_trading_day(current):
                found += 1
        return current

    def prev_trading_day(self, value: date | datetime | str | pd.Timestamp, n: int = 1) -> date:
        if int(n) <= 0:
            return _to_date(value)
        current = _to_date(value)
        found = 0
        while found < int(n):
            current -= timedelta(days=1)
            if self.is_trading_day(current):
                found += 1
        return current

    def trading_days_between(self, start: date | datetime | str | pd.Timestamp, end: date | datetime | str | pd.Timestamp) -> list[date]:
        start_date = _to_date(start)
        end_date = _to_date(end)
        if start_date > end_date:
            start_date, end_date = end_date, start_date
        days: list[date] = []
        current = start_date
        while current <= end_date:
            if self.is_trading_day(current):
                days.append(current)
            current += timedelta(days=1)
        return days

    def trading_days_count(self, start: date | datetime | str | pd.Timestamp, end: date | datetime | str | pd.Timestamp) -> int:
        return len(self.trading_days_between(start, end))

    def is_trading_hour(self, value: datetime | pd.Timestamp | str) -> bool:
        current = pd.Timestamp(value).to_pydatetime()
        if not _is_rule_trading_day(current.date()):
            return False
        clock = current.time()
        return time(9, 30) <= clock <= time(11, 30) or time(13, 0) <= clock <= time(15, 0)

    def refresh(self) -> bool:
        try:
            fetched = self._fetch_calendar()
        except Exception as exc:  # noqa: BLE001
            warnings.warn(f"交易日历获取失败，使用内置规则: {exc}", RuntimeWarning, stacklevel=2)
            logger.warning("trading_calendar_fetch_failed exchange=%s error=%s", self.exchange.value, exc)
            self._cached_dates = None
            self._coverage = None
            return False
        self._write_cache(fetched)
        self._cached_dates, self._coverage = _dates_from_frame(fetched)
        return True

    def coverage(self) -> dict[str, str | int | bool | None]:
        cached = self._get_cached_dates()
        if not cached or not self._coverage:
            return {"exchange": self.exchange.value, "cache_path": str(self.cache_path), "has_cache": False, "start": None, "end": None, "trading_days": 0}
        return {
            "exchange": self.exchange.value,
            "cache_path": str(self.cache_path),
            "has_cache": True,
            "start": self._coverage[0].isoformat(),
            "end": self._coverage[1].isoformat(),
            "trading_days": len(cached),
        }

    def _get_cached_dates(self) -> set[date] | None:
        if self._cached_dates is not None:
            return self._cached_dates
        if self._cache_is_valid():
            try:
                frame = pd.read_csv(self.cache_path)
                self._cached_dates, self._coverage = _dates_from_frame(frame)
                return self._cached_dates
            except Exception as exc:  # noqa: BLE001
                logger.warning("trading_calendar_cache_read_failed path=%s error=%s", self.cache_path, exc)
        if self.auto_fetch:
            self.refresh()
        return self._cached_dates

    def _cache_is_valid(self) -> bool:
        path = Path(self.cache_path)
        if not path.exists():
            return False
        updated_at = datetime.fromtimestamp(path.stat().st_mtime)
        return datetime.now() - updated_at <= timedelta(days=int(self.cache_ttl_days))

    def _fetch_calendar(self) -> pd.DataFrame:
        if self.fetch_fn is not None:
            return self.fetch_fn()
        import akshare as ak

        return ak.tool_trade_date_hist_sina()

    def _write_cache(self, frame: pd.DataFrame) -> None:
        prepared = _prepare_calendar_frame(frame)
        path = Path(self.cache_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        prepared.to_csv(path, index=False)


def _prepare_calendar_frame(frame: pd.DataFrame) -> pd.DataFrame:
    dates, _ = _dates_from_frame(frame)
    return pd.DataFrame({"trade_date": [item.isoformat() for item in sorted(dates)]})


def _dates_from_frame(frame: pd.DataFrame) -> tuple[set[date], tuple[date, date] | None]:
    if frame is None or frame.empty:
        return set(), None
    data = frame.copy()
    data.columns = [str(column).strip() for column in data.columns]
    column = "trade_date" if "trade_date" in data.columns else "date" if "date" in data.columns else data.columns[0]
    values = pd.to_datetime(data[column], errors="coerce").dropna()
    dates = {item.date() for item in values}
    if not dates:
        return set(), None
    return dates, (min(dates), max(dates))


def _to_date(value: date | datetime | str | pd.Timestamp) -> date:
    return pd.Timestamp(value).date()


def _is_rule_trading_day(value: date) -> bool:
    if value.weekday() >= 5:
        return False
    return value not in _KNOWN_MAINLAND_HOLIDAYS


def _date_range(start: str, end: str) -> set[date]:
    return {item.date() for item in pd.date_range(start, end, freq="D")}


_KNOWN_MAINLAND_HOLIDAYS: set[date] = {
    date(2024, 1, 1),
    *_date_range("2024-02-09", "2024-02-17"),
    *_date_range("2024-04-04", "2024-04-06"),
    *_date_range("2024-05-01", "2024-05-05"),
    date(2024, 6, 10),
    *_date_range("2024-09-15", "2024-09-17"),
    *_date_range("2024-10-01", "2024-10-07"),
    date(2025, 1, 1),
    *_date_range("2025-01-28", "2025-02-04"),
    *_date_range("2025-04-04", "2025-04-06"),
    *_date_range("2025-05-01", "2025-05-05"),
    *_date_range("2025-05-31", "2025-06-02"),
    *_date_range("2025-10-01", "2025-10-08"),
    date(2026, 1, 1),
    *_date_range("2026-02-16", "2026-02-23"),
    *_date_range("2026-04-04", "2026-04-06"),
    *_date_range("2026-05-01", "2026-05-05"),
    date(2026, 6, 19),
    *_date_range("2026-09-25", "2026-09-27"),
    *_date_range("2026-10-01", "2026-10-07"),
}
