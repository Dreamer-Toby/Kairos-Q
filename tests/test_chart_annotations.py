import json
import subprocess
import sys
from datetime import date

import pandas as pd
import pytest

from src.agent.chart import ChartAgent
from src.data.chart_annotations import ChartAnnotations
from src.data.daily_cache import DailyCache
from src.visualization.daily_chart import chart_document
from src.data.bar_intervals import weekly_bars


def test_annotations_persist_and_concurrent_edits_keep_other_lines(tmp_path):
    db = tmp_path / 'daily.sqlite'
    agent = ChartAgent(db)
    first = agent.draw('AAPL', {'kind':'horizontal','price':100,'label':'Support','important':True})
    ui = ChartAnnotations(DailyCache(db))
    second = ui.upsert('AAPL', {'kind':'trend','points':[{'time':'2025-01-10','value':120},{'time':'2025-01-03','value':110}]})
    agent.draw('AAPL', dict(first, price=105))
    saved = ChartAgent(db).list('AAPL')
    assert len(saved) == 2
    assert next(d for d in saved if d['id']==first['id'])['price'] == 105
    assert second['points'][0]['time'] == '2025-01-03'
    ui.delete('AAPL', [second['id']])
    assert len(agent.list('AAPL')) == 1
    assert agent.list('MSFT') == []
    with pytest.raises(ValueError):
        agent.draw('AAPL', dict(first, price=float('nan')))
    assert len(agent.list('AAPL')) == 1


def test_cli_round_trip_uses_isolated_store(tmp_path):
    prefix = [sys.executable, '-m', 'src.agent.chart', '--db', str(tmp_path/'agent.sqlite')]
    line = json.loads(subprocess.check_output(prefix + ['horizontal','--symbol','MSFT','--price','300','--label','Test','--important']))
    rows = json.loads(subprocess.check_output(prefix + ['list','--symbol','MSFT']))
    assert rows[0]['id'] == line['id'] and rows[0]['important']
    subprocess.check_call(prefix + ['delete','--symbol','MSFT','--id',line['id']])
    assert json.loads(subprocess.check_output(prefix + ['list','--symbol','MSFT'])) == []


def test_weekly_endpoint_mapping_and_volume_averages():
    idx = pd.bdate_range('2025-01-06', periods=110)
    daily = pd.DataFrame({'open':10.,'high':12.,'low':9.,'close':11.,'volume':range(110)}, index=idx)
    frame = weekly_bars(daily, as_of=idx[-1].date())
    drawing = {'id':'test','kind':'trend','points':[{'time':'2025-01-07','value':10},{'time':'2025-01-15','value':11}]}
    text = chart_document(frame, symbol='AAPL', visible_start=idx[0], drawings=[drawing])
    payload = json.loads(text.split('const input = ',1)[1].split(';\nconst L',1)[0])
    assert [p['plot_time'] for p in payload['drawings'][0]['points']] == ['2025-01-10','2025-01-17']
    assert payload['bars'][19]['vma20'] == frame.volume.iloc[:20].mean()
    assert payload['bars'][0]['vma5'] is None
    assert 'plot_time' not in drawing['points'][0]


def test_watchlist_order_and_pin_survive_save_restart_and_removal(tmp_path):
    cache = DailyCache(tmp_path/'daily.sqlite')
    cache.save_watchlist({'AAPL':'Apple','MSFT':'Microsoft','V':'Visa'})
    cache.move_symbol('V', -1)
    assert list(cache.watchlist()) == ['AAPL','V','MSFT']
    cache.pin_symbol('MSFT', True)
    assert list(cache.watchlist()) == ['MSFT','AAPL','V']
    updated = cache.watchlist(); updated['BAC'] = 'Bank'
    cache.save_watchlist(updated)
    reopened = DailyCache(cache.path)
    assert reopened.pinned_symbols() == {'MSFT'}
    reopened.move_symbol('AAPL', -1)  # pinned/unpinned boundary
    assert list(reopened.watchlist()) == ['MSFT','AAPL','V','BAC']
    reopened.pin_symbol('MSFT',False)
    assert not reopened.pinned_symbols()
