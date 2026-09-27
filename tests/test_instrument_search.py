import sys
from types import SimpleNamespace
from src.data.instrument_search import local_matches, search_instruments


def test_local_chinese_names_and_hk_aliases():
    assert local_matches('腾讯', {})[0]['symbol'] == '00700.HK'
    assert local_matches('700.HK', {})[0]['symbol'] == '00700.HK'
    assert local_matches('亚马逊', {})[0]['symbol'] == 'AMZN'
    assert local_matches('测试ETF', {'510300': '测试ETF'})[0]['symbol'] == '510300'
    assert local_matches('', {}) == []


def test_remote_lookup_filters_unsupported_markets_and_deduplicates(monkeypatch):
    calls = []
    def search(query, **kwargs):
        calls.append((query, kwargs))
        return SimpleNamespace(quotes=[
            {'symbol': 'AMD', 'shortname': 'AMD', 'quoteType': 'EQUITY', 'exchange': 'NMS'},
            {'symbol': '0700.HK', 'shortname': 'Tencent', 'quoteType': 'EQUITY', 'exchange': 'HKG'},
            {'symbol': '00700.HK', 'quoteType': 'EQUITY', 'exchange': 'HKG'},
            {'symbol': '600000.SS', 'shortname': 'Bank', 'quoteType': 'EQUITY', 'exchange': 'SHH'},
            {'symbol': 'VOD.L', 'quoteType': 'EQUITY', 'exchange': 'LSE'},
            {'symbol': 'BTC-USD', 'quoteType': 'CRYPTOCURRENCY', 'exchange': 'CCC'},
        ])
    monkeypatch.setitem(sys.modules, 'yfinance', SimpleNamespace(Search=search))
    result = search_instruments('00700.HK')
    assert [r['symbol'] for r in result] == ['AMD', '00700.HK', '600000']
    assert calls[0][0] == '0700.HK'
    assert calls[0][1]['news_count'] == 0
