"""Local financial chart; browser interactions never request market data."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

import pandas as pd
import streamlit.components.v1 as components

_ASSETS = Path(__file__).with_name('assets')


@lru_cache(maxsize=1)
def _chart_template() -> str:
    template = (_ASSETS / 'daily_chart.html').read_text(encoding='utf-8')
    library = (_ASSETS / 'lightweight-charts-5.2.1.js').read_text(encoding='utf-8')
    return template.replace('/* CHART_LIBRARY */', library)


def chart_document(frame: pd.DataFrame, *, symbol: str, visible_start: pd.Timestamp) -> str:
    # Calculate indicators before setting the visible range so earlier history is
    # available when panning and MA60 is correct at the start of a 3-month view.
    data = frame[['open', 'high', 'low', 'close', 'volume']].copy().sort_index()
    for period in (20, 60):
        data[f'ma{period}'] = data.close.rolling(period).mean()
    data.insert(0, 'time', data.index.strftime('%Y-%m-%d'))
    payload = dict(symbol=symbol, currency=frame.attrs.get('currency', ''),
                   volumeUnit=frame.attrs.get('volume_unit', '源单位'),
                   basis=frame.attrs.get('price_basis', 'qfq'), interval=frame.attrs.get('interval', '1d'),
                   visibleStart=pd.Timestamp(visible_start).strftime('%Y-%m-%d'),
                   bars=json.loads(data.to_json(orient='records', double_precision=10)))
    # JSON is inside a script element; a user-supplied symbol must not close it.
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    return _chart_template().replace('/* CHART_PAYLOAD */', encoded)


def render_daily_chart(frame: pd.DataFrame, *, symbol: str, visible_start: pd.Timestamp) -> None:
    components.html(chart_document(frame, symbol=symbol, visible_start=visible_start), height=680, scrolling=False)
