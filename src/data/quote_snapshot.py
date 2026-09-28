"""Latest HK/US valuation snapshots; never used as historical daily factors."""
from datetime import datetime, timedelta, timezone
import json
import math

from src.data.daily_cache import DailyCache, SYMBOL_CACHE_LIMIT_BYTES
from src.market.instruments import yahoo_symbol, market_for_symbol, INDEX_MARKETS

FIELDS = {'trailingPE': 'pe_ttm', 'forwardPE': 'pe_forward', 'priceToBook': 'pb', 'marketCap': 'market_cap',
          'trailingEps': 'eps_ttm', 'dividendYield': 'dividend_yield', 'fiftyTwoWeekHigh': 'high_52w',
          'fiftyTwoWeekLow': 'low_52w', 'averageVolume': 'average_volume', 'sharesOutstanding': 'shares_outstanding'}


def fetch_snapshot(symbol: str) -> dict:
    import yfinance as yf
    info = yf.Ticker(yahoo_symbol(symbol)).get_info()
    if not info or not info.get('quoteType'):
        raise ValueError('行情源未返回估值资料')
    result = {name: float(info[key]) for key, name in FIELDS.items()
              if isinstance(info.get(key), (int, float)) and math.isfinite(info[key])}
    # yfinance's dividendYield is expressed in percent, retained as source units.
    result.update(currency=info.get('currency'), financial_currency=info.get('financialCurrency'),
                  quote_type=info.get('quoteType'), name=info.get('shortName'), source='Yahoo Finance',
                  market_time=info.get('regularMarketTime'))
    return result


def snapshot(symbol: str, cache: DailyCache, *, refresh: bool = True, fetch=fetch_snapshot) -> dict:
    if market_for_symbol(symbol) not in {'HK', 'US'} or symbol in INDEX_MARKETS:
        return {}
    now = datetime.now(timezone.utc)
    with cache.connect() as con:
        con.execute('BEGIN IMMEDIATE')
        row = con.execute('SELECT payload,fetched_at,retry_after,error FROM quote_snapshots WHERE symbol=?', (symbol,)).fetchone()
        saved = json.loads(row[0]) if row else {}
        if row:
            saved.update(fetched_at=row[1], error=row[3])
        fresh = row and row[1] and datetime.fromisoformat(row[1]) > now - timedelta(hours=24)
        cooling = row and row[2] and datetime.fromisoformat(row[2]) > now
        if not refresh or fresh or cooling:
            return saved
        try:
            value = fetch(symbol)
            encoded = json.dumps(value, ensure_ascii=False, allow_nan=False)
            con.execute('INSERT OR REPLACE INTO quote_snapshots VALUES (?,?,?,NULL,NULL)', (symbol, encoded, now.isoformat()))
            if cache._symbol_bytes(con, symbol) > SYMBOL_CACHE_LIMIT_BYTES:
                raise ValueError('估值资料超过缓存预算')
            con.commit()
            return dict(value, fetched_at=now.isoformat())
        except Exception as exc:
            con.rollback()
            with con:
                con.execute('INSERT INTO quote_snapshots VALUES (?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET retry_after=excluded.retry_after,error=excluded.error',
                            (symbol, '{}', None, (now + timedelta(seconds=30)).isoformat(), str(exc)[:2000]))
            return dict(saved, error=str(exc))
