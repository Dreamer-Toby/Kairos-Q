from datetime import date, datetime, timezone, timedelta
from types import SimpleNamespace
import sys

import pandas as pd
import pytest

from src.data.global_provider import GlobalDailyProvider
from src.data.daily_cache import DailyCache, SHANGHAI
from src.market.instruments import normalize_market_symbol, market_for_symbol, completed_market_date


@pytest.mark.parametrize('raw,expected,market', [('700.HK','00700.HK','HK'), ('00700','00700.HK','HK'),
    ('HK09988','09988.HK','HK'), ('aapl','AAPL','US'), ('BRK.B','BRK-B','US'), ('ST','ST','US'),
    ('510300.SH','510300','CN'), ('*ST600000','600000','CN')])
def test_market_symbols_are_unambiguous(raw, expected, market):
    assert normalize_market_symbol(raw) == expected
    assert market_for_symbol(raw) == market


def test_us_cutoff_and_dst_do_not_use_shanghai_day():
    # Monday China morning is still Sunday New York; Friday is the last bar.
    assert completed_market_date('AAPL', datetime(2024,7,8,2,tzinfo=timezone.utc)) == date(2024,7,5)
    assert completed_market_date('AAPL', datetime(2024,7,8,22,tzinfo=timezone.utc)) == date(2024,7,8)
    assert completed_market_date('AAPL', datetime(2024,1,8,22,tzinfo=timezone.utc)) == date(2024,1,5)
    assert completed_market_date('AAPL', datetime(2024,1,8,23,tzinfo=timezone.utc)) == date(2024,1,8)
    assert completed_market_date('00700.HK', datetime(2024,1,8,10,tzinfo=timezone.utc)) == date(2024,1,8)


def mock_yahoo(monkeypatch, calls, currency='USD'):
    class Ticker:
        def __init__(self, symbol):
            self.symbol = symbol
        def history(self, **kwargs):
            calls.append((self.symbol, kwargs))
            index = pd.date_range(kwargs['start'], pd.Timestamp(kwargs['end']) - pd.Timedelta(days=1), tz='America/New_York', name='Date')
            return pd.DataFrame({'Open': 100., 'High': 110., 'Low': 90., 'Close': 100., 'Adj Close': 50.,
                                 'Volume': 1000., 'Dividends': 1., 'Stock Splits': 0.}, index=index)
        def get_history_metadata(self):
            return {'currency': currency, 'exchangeTimezoneName': 'America/New_York'}
    monkeypatch.setitem(sys.modules, 'yfinance', SimpleNamespace(Ticker=Ticker))


@pytest.mark.parametrize('symbol,currency,query', [('AAPL','USD','AAPL'), ('00700.HK','HKD','0700.HK')])
def test_global_history_retains_actions_metadata_and_cache(monkeypatch,tmp_path,symbol,currency,query):
    calls=[]
    mock_yahoo(monkeypatch,calls,currency)
    p=GlobalDailyProvider(cache_dir=tmp_path)
    first=p.get_symbol_history(symbol,date(2024,1,2),date(2024,1,5))
    second=GlobalDailyProvider(cache_dir=tmp_path).get_symbol_history(symbol,date(2024,1,2),date(2024,1,5))
    assert len(calls)==1
    assert calls[0][0]==query
    assert calls[0][1]['end']=='2024-01-06'
    assert calls[0][1]['prepost'] is False
    assert first.close.iloc[0]==50 and first.raw_close.iloc[0]==100
    assert first.dividends.iloc[0]==1 and first.volume.iloc[0]==1000
    assert 'amount' not in first and 'turnover_rate' not in first
    assert first.attrs['currency']==currency and first.attrs['volume_unit']=='shares'
    pd.testing.assert_frame_equal(first,second)
    assert second.attrs==first.attrs
    assert second.index.tz is None
    p.get_symbol_history(symbol,date(2024,1,2),date(2024,1,6))
    assert calls[-1][1]['start']=='2024-01-05'


def test_failure_cooldown_is_thirty_seconds_and_expires(tmp_path):
    cache=DailyCache(tmp_path/'daily.sqlite')
    now=datetime.now(SHANGHAI)
    calls=[]
    def broken(a,b):
        calls.append(1)
        raise OSError('down')
    for _ in range(2):
        with pytest.raises((OSError,RuntimeError)):
            cache.history('AAPL','yahoo_us','qfq',date(2024,1,1),date(2024,1,5),broken)
    assert len(calls)==1
    with cache.connect() as con:
        expiry=datetime.fromisoformat(con.execute('SELECT retry_after FROM failures').fetchone()[0])
        assert 29 <= (expiry-now).total_seconds() <= 32
        with con:
            con.execute('UPDATE failures SET retry_after=?',((now-timedelta(seconds=1)).isoformat(),))
    with pytest.raises(OSError):
        cache.history('AAPL','yahoo_us','qfq',date(2024,1,1),date(2024,1,5),broken)
    assert len(calls)==2


def test_old_fifteen_minute_failures_are_capped(tmp_path):
    cache=DailyCache(tmp_path/'daily.sqlite')
    now=datetime.now(SHANGHAI)
    with cache.connect() as con, con:
        con.execute("DELETE FROM settings WHERE key='cooldown_30s'")
        con.execute("INSERT INTO failures VALUES ('AAPL','yahoo_us','qfq',?,'down')",((now+timedelta(minutes=15)).isoformat(),))
    DailyCache(cache.path)
    with cache.connect() as con:
        expiry=datetime.fromisoformat(con.execute('SELECT retry_after FROM failures').fetchone()[0])
        assert (expiry-now).total_seconds()<32


def test_global_watchlist_aliases_persist(tmp_path):
    cache=DailyCache(tmp_path/'daily.sqlite')
    cache.save_watchlist({'700.HK':'Tencent','00700':'腾讯','BRK.B':'Berkshire','AAPL':'Apple'})
    assert cache.watchlist()=={'00700.HK':'腾讯','BRK-B':'Berkshire','AAPL':'Apple'}


def test_currency_mixing_is_rejected_before_backtest():
    from src.engines.backtrader_engine import BacktraderEngine
    from src.engines.base import BacktestConfig
    from src.strategies import BuyAndHoldStrategy
    with pytest.raises(ValueError,match='跨币种'):
        BacktraderEngine().run({'AAPL':pd.DataFrame(),'00700.HK':pd.DataFrame()},BuyAndHoldStrategy(),
            BacktestConfig(symbols=['AAPL','00700.HK'],start_date=date(2024,1,1),end_date=date(2024,1,5),
                           initial_cash=10000,commission=0,strategy_params={}))


def test_us_scheduler_is_not_skipped_for_cn_holiday(monkeypatch):
    from src.scheduler import tasks
    calls=[]
    monkeypatch.setattr(tasks,'_is_task_trading_day',lambda day:False)
    class Provider:
        def get_history(self,symbols,start,end,**kwargs):
            calls.append(symbols)
            return {symbols[0]:pd.DataFrame({'close':[1.]})}
    monkeypatch.setattr(tasks,'get_data_provider',lambda p:Provider())
    assert tasks.daily_data_update(['AAPL'],end_date='2024-10-01')['rows']=={'AAPL':1}
    assert calls==[['AAPL']]
