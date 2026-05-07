from __future__ import annotations

from datetime import datetime, time
import threading
import time as time_module
from typing import Any, Callable
import warnings

import pandas as pd

from src.data.calendar import TradingCalendar
from src.data.symbol_utils import normalize_symbol
from src.data.realtime.base import RealtimeDataProvider
from src.data.realtime.quote import Quote
from src.logging import get_logger


class AKShareRealtimeProvider(RealtimeDataProvider):
    """Polling AKShare realtime quote provider for A-share snapshots."""

    provider_id = "akshare"

    def __init__(
        self,
        *,
        poll_interval_seconds: int = 10,
        fetch_fn: Callable[[], pd.DataFrame] | None = None,
        clock: Callable[[], datetime] | None = None,
        calendar: TradingCalendar | None = None,
    ) -> None:
        self.poll_interval_seconds = max(5, min(int(poll_interval_seconds), 60))
        self.fetch_fn = fetch_fn
        self.clock = clock or datetime.now
        self.calendar = calendar or TradingCalendar(auto_fetch=False)
        self.logger = get_logger(__name__)
        self._symbols: set[str] = set()
        self._snapshots: dict[str, Quote] = {}
        self._callbacks: list[Callable[[Quote], None]] = []
        self._running = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def subscribe(self, symbols: list[str]) -> None:
        with self._lock:
            self._symbols.update(normalize_symbol(symbol) for symbol in symbols)

    def unsubscribe(self, symbols: list[str]) -> None:
        targets = {normalize_symbol(symbol) for symbol in symbols}
        with self._lock:
            self._symbols.difference_update(targets)
            for symbol in targets:
                self._snapshots.pop(symbol, None)

    def get_snapshot(self, symbol: str) -> Quote | None:
        with self._lock:
            return self._snapshots.get(normalize_symbol(symbol))

    def get_all_snapshots(self) -> dict[str, Quote]:
        with self._lock:
            return dict(self._snapshots)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, name="akshare-realtime-provider", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2)

    def is_running(self) -> bool:
        return bool(self._running)

    def on_quote(self, callback: Callable[[Quote], None]) -> None:
        self._callbacks.append(callback)

    def is_trading_time(self, now: datetime | None = None) -> bool:
        current_dt = now or self.clock()
        if hasattr(self.calendar, "is_trading_hour"):
            return bool(self.calendar.is_trading_hour(current_dt))
        current = current_dt.time()
        return time(9, 30) <= current <= time(11, 30) or time(13, 0) <= current <= time(15, 0)

    def poll_once(self, *, force: bool = False) -> dict[str, Quote]:
        if not force and not self.is_trading_time():
            return {}
        with self._lock:
            subscribed = set(self._symbols)
        if not subscribed:
            return {}
        try:
            raw = self._fetch()
        except Exception as exc:  # noqa: BLE001
            warnings.warn(f"AKShare 实时行情获取失败: {exc}", RuntimeWarning, stacklevel=2)
            self.logger.warning("akshare_realtime_fetch_failed error=%s", exc)
            return {}
        quotes = _quotes_from_frame(raw, subscribed, timestamp=self.clock())
        with self._lock:
            self._snapshots.update(quotes)
        for quote in quotes.values():
            for callback in list(self._callbacks):
                callback(quote)
        return quotes

    def _poll_loop(self) -> None:
        while self._running:
            self.poll_once()
            time_module.sleep(self.poll_interval_seconds)

    def _fetch(self) -> pd.DataFrame:
        if self.fetch_fn is not None:
            return self.fetch_fn()
        import akshare as ak

        return ak.stock_zh_a_spot_em()


def _quotes_from_frame(frame: pd.DataFrame, subscribed: set[str], *, timestamp: datetime) -> dict[str, Quote]:
    if frame is None or frame.empty:
        return {}
    data = frame.copy()
    data.columns = [str(column).strip() for column in data.columns]
    symbol_column = _first_existing(data, ["代码", "symbol", "code"])
    if symbol_column is None:
        return {}
    quotes: dict[str, Quote] = {}
    for _, row in data.iterrows():
        symbol = normalize_symbol(str(row.get(symbol_column, "")))
        if symbol not in subscribed:
            continue
        quote = Quote(
            symbol=symbol,
            timestamp=timestamp,
            last_price=_value(row, ["最新价", "last_price", "close"]),
            open=_value(row, ["今开", "open"]),
            high=_value(row, ["最高", "high"]),
            low=_value(row, ["最低", "low"]),
            pre_close=_value(row, ["昨收", "pre_close"]),
            volume=_value(row, ["成交量", "volume"]),
            amount=_value(row, ["成交额", "amount"]),
            turnover=_optional_value(row, ["换手率", "turnover"]),
            bid_price=_optional_value(row, ["买一", "bid_price"]),
            ask_price=_optional_value(row, ["卖一", "ask_price"]),
            bid_volume=_optional_value(row, ["买一量", "bid_volume"]),
            ask_volume=_optional_value(row, ["卖一量", "ask_volume"]),
            change_pct=_optional_value(row, ["涨跌幅", "change_pct"]),
        )
        quotes[symbol] = quote
    return quotes


def _first_existing(frame: pd.DataFrame, candidates: list[str]) -> str | None:
    for candidate in candidates:
        if candidate in frame.columns:
            return candidate
    return None


def _value(row: pd.Series, candidates: list[str]) -> float:
    value = _optional_value(row, candidates)
    return 0.0 if value is None else float(value)


def _optional_value(row: pd.Series, candidates: list[str]) -> float | None:
    for candidate in candidates:
        if candidate in row.index:
            try:
                value = float(row[candidate])
            except Exception:
                return None
            if pd.isna(value):
                return None
            return value
    return None
