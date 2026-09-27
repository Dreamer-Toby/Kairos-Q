import json

import pandas as pd

from src.data.bar_intervals import weekly_bars
from src.visualization.daily_chart import chart_document


def payload_from(document):
    return json.loads(document.split('const input = ', 1)[1].split(';\nconst L', 1)[0])


def test_chart_keeps_history_for_panning_and_ma_warmup():
    index = pd.bdate_range('2025-01-01', periods=100)
    frame = pd.DataFrame({'open': range(100), 'high': range(100), 'low': range(100),
                          'close': range(100), 'volume': 1000}, index=index)
    frame.attrs.update(currency='USD', volume_unit='shares')
    document = chart_document(frame, symbol='AAPL', visible_start=index[75])
    data = payload_from(document)
    assert len(data['bars']) == 100  # display range must not discard pan history
    assert data['visibleStart'] == index[75].strftime('%Y-%m-%d')
    assert data['bars'][75]['ma60'] == sum(range(16, 76))/60
    assert data['bars'][0]['ma60'] is None
    assert data['currency'] == 'USD'
    assert '<script src=' not in document  # cached data charts work offline


def test_chart_metadata_cannot_break_out_of_script():
    frame = pd.DataFrame({'open': [1.], 'high': [2.], 'low': [.5], 'close': [1.5], 'volume': [float('nan')]},
                         index=pd.to_datetime(['2025-01-01']))
    symbol = '</script><script>alert(1)</script>'
    document = chart_document(frame, symbol=symbol, visible_start=frame.index[0])
    assert symbol not in document
    assert payload_from(document)['symbol'] == symbol
    assert payload_from(document)['bars'][0]['volume'] is None


def test_weekly_chart_moving_averages_use_weeks():
    index = pd.bdate_range('2023-01-02', periods=400)
    daily = pd.DataFrame({'open': range(400), 'high': range(400), 'low': range(400),
                          'close': range(400), 'volume': 100.}, index=index)
    weekly = weekly_bars(daily, as_of=index[-1].date())
    data = payload_from(chart_document(weekly, symbol='AAPL', visible_start=index[250]))
    assert data['interval'] == '1wk'
    assert len(data['bars']) == 80
    assert data['bars'][60]['ma60'] == weekly.close.iloc[1:61].mean()
    assert data['bars'][19]['ma20'] == weekly.close.iloc[:20].mean()
