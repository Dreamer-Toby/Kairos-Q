from datetime import timedelta
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from src.data.daily_cache import DailyCache, completed_daily_date
from src.visualization import daily_dashboard, watchlist_ui, daily_settings


def dashboard(tmp_path, monkeypatch, symbols=None):
    cache = DailyCache(tmp_path / 'daily.sqlite')
    cache.save_watchlist(symbols if symbols is not None else {'510300': '测试ETF'})
    end = completed_daily_date()
    start = end - timedelta(days=364)
    frame = pd.DataFrame({'open': 10., 'high': 12., 'low': 9., 'close': 11., 'volume': 1000.}, index=pd.bdate_range(start, end, name='date'))
    cache.history('510300', 'akshare_etf', 'qfq', start, end, lambda a, b: frame)
    monkeypatch.setattr(daily_dashboard, 'DailyCache', lambda: cache)
    monkeypatch.setattr(daily_settings, 'DailyCache', lambda: cache)
    monkeypatch.setattr(daily_dashboard, 'initialize_ui', lambda: None)
    monkeypatch.setattr(daily_dashboard, '_sync', lambda *args: [])
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
    assert not app.exception
    return app, cache


def test_dashboard_shows_quotes_without_technical_details(tmp_path, monkeypatch):
    app, cache = dashboard(tmp_path, monkeypatch)
    assert app.metric[0].value == '11.00'
    assert not app.text_area
    assert not app.dataframe
    assert all(m.label not in {'缓存占用', '本地日线'} for m in app.metric)
    app.selectbox(key='chart_window').set_value('5年').run()
    app.segmented_control(key='chart_interval').set_value('周线').run()
    assert app.metric[0].label.startswith('周收盘')
    assert not app.exception
    app.button(key='remove_510300').click().run()
    assert not app.exception
    assert cache.watchlist() == {}
    assert app.session_state.daily_selected is None
    assert any('添加或选择' in info.value for info in app.info)
    app.run()
    assert cache.watchlist() == {}


def test_search_add_duplicate_and_remove_selection(tmp_path, monkeypatch):
    app, cache = dashboard(tmp_path, monkeypatch)
    monkeypatch.setattr(watchlist_ui, '_search', lambda q: ([{'symbol': 'AMD', 'name': 'AMD', 'market': 'US'}], ''))
    app.text_input[0].set_value('AMD')
    next(b for b in app.button if b.label == '搜索').click().run()
    app.button(key='add_AMD').click().run()
    assert not app.exception
    assert cache.watchlist() == {'510300': '测试ETF', 'AMD': 'AMD'}
    assert app.session_state.daily_selected == 'AMD'
    assert app.button(key='add_AMD').disabled
    app.button(key='remove_AMD').click().run()
    assert app.session_state.daily_selected == '510300'
    assert cache.watchlist() == {'510300': '测试ETF'}


def test_search_failure_does_not_expose_exception(tmp_path, monkeypatch):
    app, _ = dashboard(tmp_path, monkeypatch)
    monkeypatch.setattr(watchlist_ui, '_search', lambda q: ([], 'private endpoint stack trace'))
    app.text_input[0].set_value('unknown')
    next(b for b in app.button if b.label == '搜索').click().run()
    assert any('搜索暂时不可用' in i.value for i in app.info)
    assert 'private endpoint' not in str([i.value for i in app.info])


def test_sync_error_details_are_only_in_settings(tmp_path, monkeypatch):
    app, cache = dashboard(tmp_path, monkeypatch)
    monkeypatch.setattr(daily_dashboard, '_sync', lambda *args: [{'标的': '510300', '状态': '待重试', '说明': 'private endpoint stack trace'}])
    app.run()
    assert any('部分行情' in i.value for i in app.caption)
    assert not app.dataframe
    app.switch_page('pages/09_settings.py').run()
    assert not app.exception
    assert any('private endpoint stack trace' in str(d.value) for d in app.dataframe)
    app.toggle[0].set_value(False).run()
    assert not DailyCache(cache.path).auto_sync_enabled()
    app.switch_page('app.py').run()
    assert not app.exception
