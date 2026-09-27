from datetime import date

import pandas as pd
import pytest

from src.data.bar_intervals import history_start, weekly_bars
from src.data.watchlist import sync_watchlist
from src.data.global_provider import GlobalDailyProvider


def test_five_year_window_includes_first_week_and_handles_leap_day():
    assert history_start(date(2026, 9, 25)) == date(2021, 9, 20)
    assert history_start(date(2024, 2, 29)) == date(2019, 2, 25)


def test_weekly_prices_actions_holidays_and_partial_week():
    # Friday holiday, a completely closed week, then a week still in progress.
    index = pd.to_datetime(['2024-03-25', '2024-03-26', '2024-03-28', '2024-04-08', '2024-04-09'])
    daily = pd.DataFrame({
        'open': [10., 11., 12., 13., 14.], 'high': [12., 14., 13., 15., 16.],
        'low': [9., 10., 11., 12., 13.], 'close': [11., 12., 12.5, 14., 15.],
        'volume': [10., 20., 30., 40., 50.], 'amount': [100., 200., 300., 400., 500.],
        'dividends': [0., .2, .3, 0., 0.], 'stock_splits': [0., 2., 3., 0., 0.],
        'capital_gains': [0., .1, 0., 0., 0.], 'turnover_rate': [1., 2., 3., 4., 5.],
        'adj_close': [11., 12., 12.5, 14., 15.],
    }, index=index)
    for field in ['open', 'high', 'low', 'close']:
        daily['raw_' + field] = daily[field] * 2
    daily.attrs.update(currency='USD', volume_unit='shares')
    weekly = weekly_bars(daily, as_of=date(2024, 4, 9))
    assert list(weekly.index) == list(index[[2, 4]])
    first, last = weekly.iloc[0], weekly.iloc[1]
    assert (first.open, first.high, first.low, first.close, first.volume) == (10., 14., 9., 12.5, 60.)
    assert (first.raw_open, first.raw_high, first.raw_low, first.raw_close) == (20., 28., 18., 25.)
    assert (first.amount, first.dividends, first.stock_splits, first.capital_gains) == (600., .5, 6., .1)
    assert first.turnover_rate_sum == 6.
    assert pd.isna(first['pct_change'])
    assert last['pct_change'] == pytest.approx(20.)
    assert last.amplitude == pytest.approx(32.)
    assert last.adj_close == 15.
    assert list(weekly.is_partial) == [False, True]
    assert list(weekly.trading_days) == [3, 2]
    assert weekly.attrs['currency'] == 'USD'
    assert weekly.attrs['interval'] == '1wk'
    daily.loc[index[1], 'dividends'] = float('nan')
    assert pd.isna(weekly_bars(daily, as_of=date(2024, 4, 9)).iloc[0].dividends)
    assert len(weekly_bars(daily, as_of=date(2024, 4, 8))) == 2
    assert weekly_bars(daily, as_of=date(2024, 3, 1)).empty


def test_five_year_backfill_reuses_existing_year_and_weekly_makes_no_requests(tmp_path, monkeypatch):
    provider = GlobalDailyProvider(cache_dir=tmp_path)
    end = date(2025, 1, 3)
    monkeypatch.setattr('src.data.watchlist.completed_market_date', lambda _: end)
    monkeypatch.setattr('src.data.global_provider.completed_market_date', lambda _: end)
    calls = []
    def fetch(symbol, a, b, adjust):
        calls.append((a, b))
        return pd.DataFrame({'open': 10., 'high': 12., 'low': 9., 'close': 11., 'volume': 100.}, index=pd.bdate_range(a, b))
    monkeypatch.setattr(provider, '_fetch_yahoo', fetch)
    provider.get_symbol_history('AAPL', date(2024, 1, 1), end)
    assert sync_watchlist(provider, symbols=['AAPL'], end=end)[0]['状态'] == '已同步'
    assert calls == [(date(2024, 1, 1), end), (history_start(end), date(2024, 1, 1))]
    assert sync_watchlist(provider, symbols=['AAPL'], end=end)[0]['状态'] == '已同步'
    daily = provider.get_symbol_history('AAPL', history_start(end), end)
    weekly = weekly_bars(daily, as_of=end)
    assert len(daily) > 1250 and len(weekly) > 250
    assert len(calls) == 2
    assert provider.daily_cache.symbol_size_bytes('AAPL') < 1_000_000
