"""Compact daily store: one row per series/date, durable interval coverage.

SQLite WAL lets the dashboard read while another process updates. A write
transaction coalesces concurrent source requests across sessions and processes.
The existing DuckDB version store remains available for research snapshots.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator
from zoneinfo import ZoneInfo
import json
import sqlite3

import numpy as np
import pandas as pd

from src.config import DATA_DIR
from src.data.cleaning import validate_ohlcv_frame

DAILY_DB_PATH = DATA_DIR / "daily.sqlite"
SHANGHAI = ZoneInfo("Asia/Shanghai")
SYMBOL_CACHE_LIMIT_BYTES = 10_000_000


def completed_daily_date(now: datetime | None = None) -> date:
    """Conservatively wait until 18:00 Shanghai time for a completed daily bar."""
    now = now or datetime.now(SHANGHAI)
    now = now.astimezone(SHANGHAI)
    day = now.date() if now.hour >= 18 else now.date() - timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


class DailyCache:
    def __init__(self, path: Path | str = DAILY_DB_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS bars (
                    symbol TEXT, provider TEXT, adjust TEXT, date TEXT,
                    payload TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY (symbol, provider, adjust, date)
                );
                CREATE TABLE IF NOT EXISTS coverage (
                    symbol TEXT, provider TEXT, adjust TEXT, start TEXT, end TEXT,
                    expires_at TEXT
                );
                CREATE INDEX IF NOT EXISTS coverage_series ON coverage(symbol, provider, adjust);
                CREATE TABLE IF NOT EXISTS failures (
                    symbol TEXT, provider TEXT, adjust TEXT, retry_after TEXT, error TEXT,
                    PRIMARY KEY (symbol, provider, adjust)
                );
                CREATE TABLE IF NOT EXISTS watchlist (
                    symbol TEXT PRIMARY KEY, name TEXT NOT NULL, position INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS series_metadata (
                    symbol TEXT, provider TEXT, adjust TEXT, payload TEXT NOT NULL,
                    PRIMARY KEY (symbol, provider, adjust)
                );
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS drawings (
                    symbol TEXT, id TEXT, payload TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(symbol,id)
                );
                CREATE TABLE IF NOT EXISTS quote_snapshots (
                    symbol TEXT PRIMARY KEY, payload TEXT NOT NULL, fetched_at TEXT,
                    retry_after TEXT, error TEXT
                );
            """)

            if 'pinned' not in {r[1] for r in con.execute('PRAGMA table_info(watchlist)')}:
                con.execute('ALTER TABLE watchlist ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0')
            with con:
                if not con.execute("SELECT 1 FROM settings WHERE key='cooldown_30s'").fetchone():
                    con.execute("UPDATE failures SET retry_after=MIN(retry_after,?)", ((datetime.now(SHANGHAI) + timedelta(seconds=30)).isoformat(),))
                    con.execute("INSERT INTO settings VALUES ('cooldown_30s','1')")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        con = sqlite3.connect(self.path, timeout=60)
        con.execute("PRAGMA journal_mode=WAL")
        try:
            yield con
        finally:
            con.close()

    @staticmethod
    def _read(con, key, start, end) -> pd.DataFrame:
        rows = con.execute(
            "SELECT date, payload FROM bars WHERE symbol=? AND provider=? AND adjust=? AND date BETWEEN ? AND ? ORDER BY date",
            (*key, str(start), str(end)),
        ).fetchall()
        if not rows:
            return pd.DataFrame()
        frame = pd.DataFrame([json.loads(row[1]) for row in rows], index=pd.to_datetime([row[0] for row in rows]))
        frame.index.name = "date"
        frame = validate_ohlcv_frame(frame)
        metadata = con.execute("SELECT payload FROM series_metadata WHERE symbol=? AND provider=? AND adjust=?", key).fetchone()
        if metadata:
            frame.attrs.update(json.loads(metadata[0]))
        return frame

    def read(self, symbol: str, provider: str, adjust: str, start: date, end: date) -> pd.DataFrame:
        with self.connect() as con:
            return self._read(con, (symbol, provider, adjust), start, end)

    @staticmethod
    def _gaps(con, key, start, end, now):
        ranges = con.execute(
            "SELECT start, end FROM coverage WHERE symbol=? AND provider=? AND adjust=? AND (expires_at IS NULL OR expires_at>?) ORDER BY start",
            (*key, now.isoformat()),
        ).fetchall()
        cursor = start
        gaps = []
        for lower, upper in ranges:
            lower, upper = date.fromisoformat(lower), date.fromisoformat(upper)
            if upper < cursor:
                continue
            if lower > end:
                break
            if lower > cursor:
                gaps.append((cursor, min(end, lower - timedelta(days=1))))
            cursor = max(cursor, upper + timedelta(days=1))
        if cursor <= end:
            gaps.append((cursor, end))
        return gaps

    @staticmethod
    def _store(con, key, frame, start, end, now):
        if not frame.empty:
            frame = validate_ohlcv_frame(frame)
            if frame.attrs:
                con.execute("INSERT OR REPLACE INTO series_metadata VALUES (?,?,?,?)", (*key, json.dumps(frame.attrs)))
            # Delete only the fetched interval; all other dates remain untouched.
            con.execute("DELETE FROM bars WHERE symbol=? AND provider=? AND adjust=? AND date BETWEEN ? AND ?", (*key, str(start), str(end)))
            rows = []
            for stamp, row in frame.iterrows():
                payload = {k: (None if pd.isna(v) else v.item() if hasattr(v, "item") else v) for k, v in row.items()}
                rows.append((*key, stamp.date().isoformat(), json.dumps(payload, allow_nan=False), now.isoformat()))
            con.executemany("INSERT OR REPLACE INTO bars VALUES (?,?,?,?,?,?)", rows)
        # An empty recent response may reflect delayed publication. Cache it for
        # this session/day, then allow another attempt without losing old bars.
        incomplete = frame.empty or frame.index[-1].date() < end
        expiry = (now + timedelta(hours=24)).isoformat() if incomplete and end >= now.date() - timedelta(days=7) else None
        con.execute("INSERT INTO coverage VALUES (?,?,?,?,?,?)", (*key, str(start), str(end), expiry))
        # Compact permanent intervals so the ledger stays small across years.
        ranges = con.execute("SELECT start,end FROM coverage WHERE symbol=? AND provider=? AND adjust=? AND expires_at IS NULL ORDER BY start", key).fetchall()
        merged = []
        for lower, upper in ranges:
            if merged and date.fromisoformat(lower) <= date.fromisoformat(merged[-1][1]) + timedelta(days=1):
                merged[-1][1] = max(merged[-1][1], upper)
            else:
                merged.append([lower, upper])
        con.execute("DELETE FROM coverage WHERE symbol=? AND provider=? AND adjust=? AND (expires_at IS NULL OR expires_at<=?)", (*key, now.isoformat()))
        con.executemany("INSERT INTO coverage VALUES (?,?,?,?,?,NULL)", [(*key, a, b) for a, b in merged])

    def history(self, symbol: str, provider: str, adjust: str, start: date, end: date,
                fetch: Callable[[date, date], pd.DataFrame]) -> pd.DataFrame:
        key = (symbol, provider, adjust)
        now = datetime.now(SHANGHAI)
        with self.connect() as con:
            # Fast read path performs no write and never contacts the source.
            if not self._gaps(con, key, start, end, now):
                return self._read(con, key, start, end)
            con.execute("BEGIN IMMEDIATE")
            gaps = self._gaps(con, key, start, end, now)
            failure = con.execute("SELECT retry_after,error FROM failures WHERE symbol=? AND provider=? AND adjust=?", key).fetchone()
            if gaps and failure and failure[0] > now.isoformat():
                con.rollback()
                raise RuntimeError(f"数据源暂不可用，{failure[0]} 后再试。缓存保留。上次错误：{failure[1]}")
            try:
                for lower, upper in gaps:
                    bounds = con.execute("SELECT MIN(date),MAX(date) FROM bars WHERE symbol=? AND provider=? AND adjust=?", key).fetchone()
                    fetch_start, fetch_end = lower, upper
                    # A single cached anchor detects qfq/hfq history rebasing.
                    # Include it even after long suspensions; five days is unsafe.
                    anchor = None
                    if adjust in {"qfq", "hfq", "split"} and bounds[0]:
                        anchor = date.fromisoformat(bounds[1] if lower > date.fromisoformat(bounds[1]) else bounds[0])
                        fetch_start, fetch_end = min(lower, anchor), max(upper, anchor)
                    frame = fetch(fetch_start, fetch_end)
                    if not frame.empty:
                        frame = validate_ohlcv_frame(frame)
                        frame = frame.loc[str(fetch_start):str(fetch_end)]
                    if anchor is not None:
                        old = self._read(con, key, anchor, anchor)
                        stamp = pd.Timestamp(anchor)
                        if stamp not in frame.index:
                            raise RuntimeError("复权校验缺少重叠交易日；保留旧缓存，请稍后重试。")
                        if not np.allclose(old.loc[stamp, ["open", "high", "low", "close"]].astype(float), frame.loc[stamp, ["open", "high", "low", "close"]].astype(float), rtol=1e-8, atol=1e-8):
                            fetch_start = min(lower, date.fromisoformat(bounds[0]))
                            fetch_end = max(upper, date.fromisoformat(bounds[1]))
                            frame = validate_ohlcv_frame(fetch(fetch_start, fetch_end))
                            frame = frame.loc[str(fetch_start):str(fetch_end)]
                            old_dates = self._read(con, key, date.fromisoformat(bounds[0]), date.fromisoformat(bounds[1])).index
                            if not old_dates.isin(frame.index).all():
                                raise RuntimeError("复权重建数据不完整，旧缓存未修改。")
                            con.execute("DELETE FROM coverage WHERE symbol=? AND provider=? AND adjust=?", key)
                    self._store(con, key, frame, fetch_start, fetch_end, now)
                con.execute("DELETE FROM failures WHERE symbol=? AND provider=? AND adjust=?", key)
                if self._symbol_bytes(con, symbol) > SYMBOL_CACHE_LIMIT_BYTES:
                    raise RuntimeError(f"{symbol} 缓存超过每股 10 MB 预算，本次更新未保存，原缓存保留。")
                con.commit()
            except Exception as exc:
                con.rollback()
                with con:
                    con.execute("INSERT OR REPLACE INTO failures VALUES (?,?,?,?,?)", (*key, (datetime.now(SHANGHAI) + timedelta(seconds=30)).isoformat(), str(exc)))
                raise
            return self._read(con, key, start, end)

    def watchlist(self) -> dict[str, str]:
        with self.connect() as con:
            initialized = con.execute("SELECT 1 FROM settings WHERE key='watchlist_initialized'").fetchone()
            if not initialized:
                from src.config import DEFAULT_WATCHLIST
                with con:
                    con.executemany("INSERT OR IGNORE INTO watchlist(symbol,name,position) VALUES (?,?,?)", [(s, n, i) for i, (s, n) in enumerate(DEFAULT_WATCHLIST.items())])
                    con.execute("INSERT OR IGNORE INTO settings VALUES ('watchlist_initialized','1')")
            return dict(con.execute("SELECT symbol,name FROM watchlist ORDER BY pinned DESC,position").fetchall())

    def save_watchlist(self, symbols: dict[str, str]) -> None:
        from src.data.symbol_utils import detect_asset_type, AssetType, normalize_symbol
        normalized = {normalize_symbol(s): str(n).strip() for s, n in symbols.items()}
        for symbol in normalized:
            if detect_asset_type(symbol) == AssetType.UNKNOWN:
                raise ValueError(f"无法识别标的：{symbol}；请输入美股代码（AAPL）、港股代码（00700.HK）或六位 A 股代码。")
        with self.connect() as con, con:
            pins = dict(con.execute('SELECT symbol,pinned FROM watchlist'))
            con.execute("DELETE FROM watchlist")
            con.executemany("INSERT INTO watchlist VALUES (?,?,?,?)", [(s, n or s, i, pins.get(s, 0)) for i, (s, n) in enumerate(normalized.items())])
            con.execute("INSERT OR REPLACE INTO settings VALUES ('watchlist_initialized','1')")

    def pinned_symbols(self) -> set[str]:
        with self.connect() as con:
            return {r[0] for r in con.execute('SELECT symbol FROM watchlist WHERE pinned=1')}

    def pin_symbol(self, symbol: str, pinned: bool) -> None:
        with self.connect() as con, con:
            con.execute('UPDATE watchlist SET pinned=? WHERE symbol=?', (int(pinned), symbol))

    def move_symbol(self, symbol: str, offset: int) -> None:
        if offset not in (-1, 1):
            raise ValueError('offset must be -1 or 1')
        with self.connect() as con, con:
            con.execute('BEGIN IMMEDIATE')
            rows = con.execute('SELECT symbol,position,pinned FROM watchlist ORDER BY pinned DESC,position').fetchall()
            index = next((i for i, row in enumerate(rows) if row[0] == symbol), -1)
            target = index + offset
            if index < 0 or not 0 <= target < len(rows) or rows[index][2] != rows[target][2]:
                return
            con.execute('UPDATE watchlist SET position=? WHERE symbol=?', (rows[target][1], symbol))
            con.execute('UPDATE watchlist SET position=? WHERE symbol=?', (rows[index][1], rows[target][0]))

    def auto_sync_enabled(self) -> bool:
        with self.connect() as con:
            row = con.execute("SELECT value FROM settings WHERE key='auto_sync'").fetchone()
            return row is None or row[0] == '1'

    def set_auto_sync(self, enabled: bool) -> None:
        with self.connect() as con, con:
            con.execute("INSERT OR REPLACE INTO settings VALUES ('auto_sync',?)", ('1' if enabled else '0',))

    def summary(self) -> pd.DataFrame:
        with self.connect() as con:
            return pd.read_sql_query("SELECT symbol,provider,adjust,COUNT(*) AS rows,MIN(date) AS start,MAX(date) AS end,MAX(updated_at) AS updated_at FROM bars GROUP BY symbol,provider,adjust ORDER BY symbol,adjust", con)

    @staticmethod
    def _symbol_bytes(con, symbol: str) -> int:
        # Shared SQLite pages cannot be attributed exactly to individual stocks.
        # Charge UTF-8 record bytes plus an index/row overhead allowance per row.
        total = 0
        for table, columns in {
            'bars': 'symbol,provider,adjust,date,payload,updated_at',
            'coverage': 'symbol,provider,adjust,start,end,expires_at',
            'series_metadata': 'symbol,provider,adjust,payload',
            'failures': 'symbol,provider,adjust,retry_after,error',
            'watchlist': 'symbol,name,position',
            'quote_snapshots': 'symbol,payload,fetched_at,retry_after,error',
            'drawings': 'symbol,id,payload,updated_at',
        }.items():
            sizes = '+'.join(f"COALESCE(length(CAST({column} AS BLOB)),0)" for column in columns.split(','))
            total += con.execute(f'SELECT COALESCE(SUM({sizes}+256),0) FROM {table} WHERE symbol=?', (symbol,)).fetchone()[0]
        return int(total)

    def symbol_size_bytes(self, symbol: str) -> int:
        with self.connect() as con:
            return self._symbol_bytes(con, symbol)

    def size_bytes(self) -> int:
        return sum(p.stat().st_size for p in (self.path, Path(str(self.path) + '-wal')) if p.exists())
