from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from src.data.akshare_provider import AKShareETFProvider, DataFetchError
from src.data.cleaning import clean_ohlcv_frame
from src.market.instruments import completed_market_date, daily_series, market_for_symbol, normalize_market_symbol, yahoo_symbol, INDEX_MARKETS


class GlobalDailyProvider(AKShareETFProvider):
    """Shared daily cache; Yahoo for HK/US, AKShare for mainland China."""

    def get_symbol_history(self, symbol: str, start_date: date, end_date: date, *,
                           adjust: str = 'qfq', use_cache: bool = True) -> pd.DataFrame:
        symbol = normalize_market_symbol(symbol)
        market = market_for_symbol(symbol)
        if market not in {'HK', 'US'}:
            return super().get_symbol_history(symbol, start_date, end_date, adjust=adjust, use_cache=use_cache)
        if start_date > end_date:
            raise ValueError('开始日期不能晚于结束日期。')
        if adjust not in {'qfq', '', 'none'}:
            raise ValueError('港美股支持 qfq（Yahoo 分红/拆股调整）或 none（仅拆股调整）；不支持 hfq。')
        end_date = min(end_date, completed_market_date(symbol))
        if start_date > end_date:
            raise DataFetchError('该市场尚无已完成的日线；按交易所当地时间 18:00 更新。')
        provider_id, cache_adjust = daily_series(symbol, adjust)
        if symbol in INDEX_MARKETS:
            adjust = 'none'
        fetch = lambda a, b: self._fetch_yahoo(symbol, a, b, adjust)
        if symbol == 'HSTECH.HK':
            fetch = self._fetch_hstech
        frame = self.daily_cache.history(symbol, provider_id, cache_adjust, start_date, end_date, fetch) if use_cache else fetch(start_date, end_date)
        if frame.empty:
            raise DataFetchError(f'{symbol} 在指定区间没有可用日线。')
        return frame

    @staticmethod
    def _fetch_hstech(start: date, end: date) -> pd.DataFrame:
        import akshare as ak
        raw = ak.stock_hk_index_daily_sina('HSTECH')
        frame = clean_ohlcv_frame(raw).loc[str(start):str(end)]
        if frame.empty:
            raise DataFetchError('恒生科技数据源返回空历史。')
        frame.attrs.update(currency='HKD', market='HK', volume_unit='shares', timezone='Asia/Hong_Kong', price_basis='index', source='Sina Finance')
        return frame

    def _fetch_yahoo(self, symbol: str, start: date, end: date, adjust: str) -> pd.DataFrame:
        import yfinance as yf

        ticker_code = yahoo_symbol(symbol)
        ticker = yf.Ticker(ticker_code)
        raw = ticker.history(start=start.isoformat(), end=(end + timedelta(days=1)).isoformat(),
                             interval='1d', auto_adjust=False, actions=True, repair=False,
                             prepost=False, timeout=15, raise_errors=True)
        if raw is None or raw.empty:
            # Yahoo errors/invalid symbols can return empty despite raise_errors.
            # Do not certify an unverified empty range as permanently covered.
            raise DataFetchError(f'{symbol} 数据源返回空日线，请稍后重试。')
        metadata = ticker.get_history_metadata()
        currency = metadata.get('currency')
        if not currency:
            raise DataFetchError(f'{symbol} 数据源未提供币种，未写入缓存。')
        raw = raw.copy()
        raw.index = pd.DatetimeIndex(raw.index).tz_localize(None).normalize()
        raw.index.name = 'date'
        raw = raw.rename(columns={'Adj Close': 'adj_close', 'Dividends': 'dividends',
                                  'Stock Splits': 'stock_splits', 'Capital Gains': 'capital_gains'})
        raw.columns = [str(c).lower() for c in raw.columns]
        if adjust == 'qfq':
            if 'adj_close' not in raw or raw.adj_close.isna().any() or (raw.close <= 0).any():
                raise DataFetchError(f'{symbol} 缺少有效复权价格。')
            factor = raw.adj_close / raw.close
            for field in ['open', 'high', 'low', 'close']:
                raw['raw_' + field] = raw[field]
                raw[field] = raw[field] * factor
        frame = clean_ohlcv_frame(raw)
        frame = frame.loc[str(start):str(end)]
        frame.attrs.update(currency=currency, market=market_for_symbol(symbol), volume_unit='shares',
                           timezone=metadata.get('exchangeTimezoneName'),
                           price_basis='Yahoo dividend/split adjusted' if adjust == 'qfq' else 'Yahoo split adjusted')
        return frame
