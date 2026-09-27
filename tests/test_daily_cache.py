from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import time

import pandas as pd
import pytest

from src.data.akshare_provider import AKShareETFProvider, DataFetchError
from src.data.daily_cache import DailyCache, completed_daily_date
from src.data.cleaning import clean_ohlcv_frame


def bars(start, end, multiplier=1):
    idx = pd.bdate_range(start, end, name="date")
    return pd.DataFrame({"open": 10. * multiplier, "high": 12. * multiplier, "low": 9. * multiplier,
                         "close": 11. * multiplier, "volume": 1234., "amount": 13574.,
                         "amplitude": 3., "pct_change": 1.2, "change": .13, "turnover_rate": .8}, index=idx)


def test_restart_subranges_and_weekends_make_no_requests(tmp_path):
    calls = []
    path = tmp_path / "daily.sqlite"
    def fetch(a, b):
        calls.append((a, b))
        return bars(a, b)
    cache = DailyCache(path)
    first = cache.history("510300", "etf", "none", date(2024, 1, 1), date(2024, 1, 7), fetch)
    second = DailyCache(path).history("510300", "etf", "none", date(2024, 1, 2), date(2024, 1, 7), fetch)
    assert len(calls) == 1
    pd.testing.assert_frame_equal(first.loc['2024-01-02':], second)
    assert second.iloc[-1].turnover_rate == .8


def test_incremental_requests_only_missing_dates(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    calls = []
    def fetch(a, b):
        calls.append((a, b))
        return bars(a, b)
    for start, end in [(8, 12), (1, 19), (2, 18)]:
        result = cache.history("510300", "etf", "none", date(2024, 1, start), date(2024, 1, end), fetch)
    assert calls == [(date(2024, 1, 8), date(2024, 1, 12)), (date(2024, 1, 1), date(2024, 1, 7)), (date(2024, 1, 13), date(2024, 1, 19))]
    assert len(result) == 13
    with cache.connect() as con:
        assert con.execute("SELECT COUNT(*) FROM coverage").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM bars").fetchone()[0] == 15


def test_internal_gaps_are_filled_not_assumed_covered(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    calls = []
    def fetch(a, b):
        calls.append((a, b))
        return bars(a, b)
    for a, b in [(1, 3), (8, 10), (1, 10)]:
        cache.history("510300", "etf", "none", date(2024, 1, a), date(2024, 1, b), fetch)
    assert calls[-1] == (date(2024, 1, 4), date(2024, 1, 7))


def test_successful_empty_range_is_cached(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    calls = []
    def fetch(a, b):
        calls.append(1)
        return pd.DataFrame()
    for _ in range(2):
        assert cache.history("510300", "etf", "none", date(2024, 2, 10), date(2024, 2, 18), fetch).empty
    assert calls == [1]


def test_concurrent_instances_coalesce_requests(tmp_path):
    caches = [DailyCache(tmp_path / "daily.sqlite") for _ in range(3)]
    calls = []
    def fetch(a, b):
        calls.append(1)
        time.sleep(.05)
        return bars(a, b)
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(c.history, "510300", "etf", "none", date(2024, 1, 1), date(2024, 1, 5), fetch) for c in caches]
        assert all(len(f.result()) == 5 for f in futures)
    assert calls == [1]


def test_failed_fetch_keeps_old_cache_and_cools_down(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    cache.history("510300", "etf", "none", date(2024, 1, 1), date(2024, 1, 5), bars)
    calls = []
    def broken(a, b):
        calls.append(1)
        raise OSError("source unavailable")
    for _ in range(2):
        with pytest.raises((RuntimeError, OSError)):
            cache.history("510300", "etf", "none", date(2024, 1, 1), date(2024, 1, 8), broken)
    assert calls == [1]
    assert len(cache.history("510300", "etf", "none", date(2024, 1, 1), date(2024, 1, 5), broken)) == 5
    with cache.connect() as con:
        assert con.execute("SELECT MAX(end) FROM coverage").fetchone()[0] == '2024-01-05'


@pytest.mark.parametrize("adjust", ["qfq", "hfq"])
def test_adjusted_data_checks_anchor_and_rebuilds_on_rebase(tmp_path, adjust):
    cache = DailyCache(tmp_path / "daily.sqlite")
    cache.history("510300", "etf", adjust, date(2024, 1, 1), date(2024, 1, 5), bars)
    calls = []
    def rebased(a, b):
        calls.append((a, b))
        return bars(a, b, multiplier=.5)
    result = cache.history("510300", "etf", adjust, date(2024, 1, 1), date(2024, 1, 8), rebased)
    assert calls == [(date(2024, 1, 5), date(2024, 1, 8)), (date(2024, 1, 1), date(2024, 1, 8))]
    assert (result.close == 5.5).all()
    assert len(result) == 6


def test_unchanged_adjustment_only_fetches_one_anchor(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    cache.history("510300", "etf", "qfq", date(2024, 1, 1), date(2024, 1, 5), bars)
    calls = []
    def fetch(a, b):
        calls.append((a, b))
        return bars(a, b)
    cache.history("510300", "etf", "qfq", date(2024, 1, 1), date(2024, 1, 9), fetch)
    assert calls == [(date(2024, 1, 5), date(2024, 1, 9))]


def test_incomplete_adjusted_rebuild_rolls_back(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    cache.history("510300", "etf", "qfq", date(2024, 1, 1), date(2024, 1, 5), bars)
    def partial(a, b):
        return bars(max(a, date(2024, 1, 3)), b, multiplier=.5)
    with pytest.raises(RuntimeError, match="不完整"):
        cache.history("510300", "etf", "qfq", date(2024, 1, 1), date(2024, 1, 8), partial)
    old = cache.read("510300", "etf", "qfq", date(2024, 1, 1), date(2024, 1, 8))
    assert len(old) == 5
    assert (old.close == 11).all()


def test_adjustment_and_source_are_isolated(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    for provider, adjust, mult in [("a", "none", 1), ("a", "qfq", .5), ("b", "none", 2)]:
        result = cache.history("510300", provider, adjust, date(2024, 1, 1), date(2024, 1, 5), lambda a, b: bars(a, b, mult))
        assert result.close.iloc[0] == 11 * mult
    assert len(cache.summary()) == 3


def test_extended_chinese_fields_survive_cleaning_and_storage(tmp_path):
    raw = bars('2024-01-01', '2024-01-02').reset_index().rename(columns={"amplitude": "振幅", "pct_change": "涨跌幅", "change": "涨跌额", "turnover_rate": "换手率"})
    raw['昨收'] = 10.87
    raw['是否停牌'] = False
    frame = clean_ohlcv_frame(raw)
    cache = DailyCache(tmp_path / "daily.sqlite")
    result = cache.history("510300", "etf", "none", date(2024, 1, 1), date(2024, 1, 2), lambda a, b: frame)
    pd.testing.assert_frame_equal(frame, result)


def test_daily_cutoff_uses_shanghai_not_mac_timezone():
    assert completed_daily_date(datetime(2024, 1, 8, 9, tzinfo=timezone.utc)) == date(2024, 1, 5)
    assert completed_daily_date(datetime(2024, 1, 8, 10, tzinfo=timezone.utc)) == date(2024, 1, 8)
    assert completed_daily_date(datetime(2024, 1, 7, 12, tzinfo=timezone.utc)) == date(2024, 1, 5)


def test_watchlist_persists_deduplicates_and_can_be_empty(tmp_path):
    cache = DailyCache(tmp_path / "daily.sqlite")
    assert cache.watchlist()
    cache.save_watchlist({'510300': '沪深300', '510300.SH': 'ETF'})
    assert DailyCache(cache.path).watchlist() == {'510300': 'ETF'}
    cache.save_watchlist({})
    assert DailyCache(cache.path).watchlist() == {}
    with pytest.raises(ValueError):
        cache.save_watchlist({'not/a/ticker': 'bad'})
    assert cache.watchlist() == {}


def test_provider_clamps_future_dates_and_reuses_cache(tmp_path, monkeypatch):
    provider = AKShareETFProvider(cache_dir=tmp_path)
    monkeypatch.setattr('src.data.akshare_provider.completed_daily_date', lambda: date(2024, 1, 5))
    calls = []
    def fetch(symbol, a, b, adjust):
        calls.append((a, b))
        return bars(a, b)
    monkeypatch.setattr(provider, '_fetch_from_akshare', fetch)
    for _ in range(2):
        provider.get_symbol_history('510300', date(2024, 1, 1), date(2024, 1, 10))
    assert calls == [(date(2024, 1, 1), date(2024, 1, 5))]
    with pytest.raises(DataFetchError):
        provider.get_symbol_history('510300', date(2024, 1, 8), date(2024, 1, 10))


def test_duckdb_snapshot_preserves_extended_fields(tmp_path):
    from src.data.db import MarketDB
    db = MarketDB(tmp_path / 'market.duckdb')
    original = bars('2024-01-01', '2024-01-05')
    version = db.upsert_frame(original, symbol='510300', provider='csv', adjust='none')
    result = db.load_frame_for_version(version)
    pd.testing.assert_frame_equal(original, result, check_freq=False)


def test_daily_backup_includes_watchlist_and_wal_data(tmp_path):
    import sqlite3
    from src.recovery.backup import BackupManager
    cache = DailyCache(tmp_path / 'daily.sqlite')
    cache.save_watchlist({'510300': 'ETF'})
    with cache.connect() as open_connection:
        cache.history('510300', 'etf', 'none', date(2024, 1, 1), date(2024, 1, 5), bars)
        result = BackupManager(tmp_path / 'backups').create_backup(sources=[cache.path])
        with sqlite3.connect(str(tmp_path / 'backups' / result.backup_id / 'daily.sqlite')) as restored:
            assert restored.execute('SELECT COUNT(*) FROM bars').fetchone()[0] == 5
            assert restored.execute('SELECT name FROM watchlist').fetchone()[0] == 'ETF'


def test_per_stock_budget_counts_all_series_and_rolls_back_new_data(tmp_path, monkeypatch):
    cache = DailyCache(tmp_path / 'daily.sqlite')
    start, end = date(2024, 1, 1), date(2024, 1, 5)
    cache.history('AAPL', 'yahoo_us', 'none', start, end, bars)
    original_size = cache.symbol_size_bytes('AAPL')
    monkeypatch.setattr('src.data.daily_cache.SYMBOL_CACHE_LIMIT_BYTES', original_size + 100)
    with pytest.raises(RuntimeError, match='10 MB'):
        cache.history('AAPL', 'yahoo_us', 'qfq', start, end, bars)
    assert cache.read('AAPL', 'yahoo_us', 'qfq', start, end).empty
    assert len(cache.read('AAPL', 'yahoo_us', 'none', start, end)) == 5
    with cache.connect() as con:
        assert not con.execute("SELECT 1 FROM coverage WHERE adjust='qfq'").fetchone()
    # A different stock gets its own budget.
    assert len(cache.history('MSFT', 'yahoo_us', 'none', start, end, bars)) == 5
