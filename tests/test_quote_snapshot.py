from datetime import datetime, timedelta, timezone
import pytest

from src.data.daily_cache import DailyCache
from src.data.quote_snapshot import snapshot
from src.market.instruments import daily_series, market_for_symbol, yahoo_symbol
from src.market.asset_type import get_asset_type, get_asset_profile, AssetType


def test_snapshot_cache_restart_stale_error_and_cooldown(tmp_path):
    cache = DailyCache(tmp_path/'daily.sqlite')
    calls=[]
    def fetch(s):
        calls.append(s)
        return {'pe_ttm':20.,'currency':'USD'}
    first = snapshot('AAPL',cache,fetch=fetch)
    second = snapshot('AAPL',DailyCache(cache.path),fetch=fetch)
    assert first['pe_ttm']==second['pe_ttm']==20. and calls==['AAPL']
    with cache.connect() as con,con:
        con.execute('UPDATE quote_snapshots SET fetched_at=?',((datetime.now(timezone.utc)-timedelta(days=2)).isoformat(),))
    def broken(s):
        calls.append(s)
        raise OSError('unavailable')
    for _ in range(2):
        stale=snapshot('AAPL',cache,fetch=broken)
        assert stale['pe_ttm']==20. and stale['error']
    assert calls==['AAPL','AAPL']
    assert snapshot('MSFT',cache,refresh=False,fetch=broken)=={}


@pytest.mark.parametrize('symbol,market,provider',[('^IXIC','US','yahoo_us'),('^HSI','HK','yahoo_hk'),('HSTECH.HK','HK','sina_hk_index')])
def test_benchmarks_are_indices_not_tradable_equities(symbol,market,provider):
    assert market_for_symbol(symbol)==market
    assert daily_series(symbol)==(provider,'none')
    assert get_asset_type(symbol)==AssetType.INDEX
    assert not get_asset_profile(symbol).tradable
    assert yahoo_symbol(symbol)==symbol
