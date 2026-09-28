"""Name/code lookup for watchlist additions; no price history is downloaded."""
from __future__ import annotations

from src.market.instruments import market_for_symbol, normalize_market_symbol

# Chinese aliases for the user's common stocks; other names/codes use source search.
COMMON_INSTRUMENTS = {
    '09988.HK': ('阿里巴巴', '阿里 Alibaba'),
    '00700.HK': ('腾讯控股', '腾讯 Tencent'),
    'MSFT': ('微软', 'Microsoft'),
    'AMZN': ('亚马逊', 'Amazon'),
    'GOOGL': ('谷歌', 'Google Alphabet'),
    'NVDA': ('英伟达', 'Nvidia'),
    'AAPL': ('苹果', 'Apple'),
    'BE': ('Bloom Energy', '布鲁姆能源'),
    'GLW': ('康宁', 'Corning'),
    'MU': ('美光科技', 'Micron'),
    'NVO': ('诺和诺德', 'Novo Nordisk'),
    'TSM': ('台积电 ADR', 'TSMC'),
    'INTC': ('英特尔', 'Intel'),
    'V': ('Visa', 'VISA 维萨'),
    'BAC': ('美国银行', 'Bank of America'),
    'TSLA': ('特斯拉', 'Tesla'),
    'META': ('Meta', 'Facebook'),
    '03690.HK': ('美团', 'Meituan'),
    '01810.HK': ('小米集团', 'Xiaomi'),
}


def local_matches(query: str, watchlist: dict[str, str]) -> list[dict]:
    query = query.strip().casefold()
    if not query:
        return []
    catalog = dict(COMMON_INSTRUMENTS)
    for code, name in watchlist.items():
        catalog[code] = (name, catalog.get(code, ('', ''))[1])
    canonical = normalize_market_symbol(query).casefold()
    return [dict(symbol=code, name=name, market=market_for_symbol(code))
            for code, (name, aliases) in catalog.items()
            if query in f'{code} {name} {aliases}'.casefold() or canonical == code.casefold()]


def search_instruments(query: str) -> list[dict]:
    import yfinance as yf
    query = query.strip()
    if not query:
        return []
    canonical = normalize_market_symbol(query)
    if market_for_symbol(canonical) == 'HK':
        query = str(int(canonical[:-3])).zfill(4) + '.HK'
    results = yf.Search(query, max_results=12, news_count=0, lists_count=0, recommended=0,
                        include_cb=False, timeout=8, raise_errors=True).quotes
    found = {}
    for row in results:
        if row.get('quoteType') not in {'EQUITY', 'ETF'}:
            continue
        raw = str(row.get('symbol', '')).upper()
        if raw.endswith(('.HK', '.SS', '.SZ', '.BJ')):
            symbol = normalize_market_symbol(raw.replace('.SS', '.SH'))
        elif row.get('exchange') in {'NYQ', 'NMS', 'NGM', 'NCM', 'ASE', 'PCX', 'BTS', 'BATS'}:
            symbol = normalize_market_symbol(raw)
        else:
            continue
        market = market_for_symbol(symbol)
        if market not in {'HK', 'US', 'CN'}:
            continue
        name = COMMON_INSTRUMENTS.get(symbol, (row.get('shortname') or row.get('longname') or symbol, ''))[0]
        found[symbol] = dict(symbol=symbol, name=name, market=market)
    return list(found.values())
