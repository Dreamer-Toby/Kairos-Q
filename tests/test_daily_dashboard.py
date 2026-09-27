from datetime import timedelta
from pathlib import Path

import pandas as pd
from streamlit.testing.v1 import AppTest

from src.data.daily_cache import DailyCache, completed_daily_date
from src.visualization import daily_dashboard


def test_daily_dashboard_renders_cached_data_and_watchlist_edits(tmp_path, monkeypatch):
    cache = DailyCache(tmp_path / 'daily.sqlite')
    cache.save_watchlist({'510300': '测试ETF'})
    end = completed_daily_date()
    start = end - timedelta(days=364)
    index = pd.bdate_range(start, end, name='date')
    frame = pd.DataFrame({'open': 10., 'high': 12., 'low': 9., 'close': 11., 'volume': 1000., 'amount': 11000.}, index=index)
    cache.history('510300', 'akshare_etf', 'qfq', start, end, lambda a, b: frame)
    monkeypatch.setattr(daily_dashboard, 'DailyCache', lambda: cache)
    monkeypatch.setattr(daily_dashboard, 'initialize_ui', lambda: None)
    monkeypatch.setattr(daily_dashboard, '_sync', lambda *args: [])
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
    assert not app.exception
    assert app.metric[0].value == '01'
    assert app.dataframe[0].value.iloc[0]['代码'] == '510300'
    app.segmented_control[1].set_value('3个月').run()
    assert not app.exception
    app.text_area[0].set_value('')
    app.button[0].click().run()
    assert not app.exception
    assert cache.watchlist() == {}
    assert app.metric[0].value == '00'


def test_sync_error_is_visible_without_hiding_cached_prices(tmp_path, monkeypatch):
    cache = DailyCache(tmp_path / 'daily.sqlite')
    cache.save_watchlist({'510300': '测试ETF'})
    monkeypatch.setattr(daily_dashboard, 'DailyCache', lambda: cache)
    monkeypatch.setattr(daily_dashboard, 'initialize_ui', lambda: None)
    monkeypatch.setattr(daily_dashboard, '_sync', lambda *args: [{'标的': '510300', '状态': '待重试', '说明': '离线'}])
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'app.py')).run()
    assert not app.exception
    assert '同步未完成' in app.warning[0].value
    assert any('暂无日线' in info.value for info in app.info)
