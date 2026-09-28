"""Local financial chart; browser interactions never request market data."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from src.data.chart_annotations import ChartAnnotations

_ASSETS = Path(__file__).with_name('assets')
_interactive_chart = components.declare_component('kairos_chart', path=str(Path(__file__).with_name('chart_component')))


@lru_cache(maxsize=1)
def _chart_template() -> str:
    template = (_ASSETS / 'daily_chart.html').read_text(encoding='utf-8')
    library = (_ASSETS / 'lightweight-charts-5.2.1.js').read_text(encoding='utf-8')
    return template.replace('/* CHART_LIBRARY */', library)


def chart_document(frame: pd.DataFrame, *, symbol: str, visible_start: pd.Timestamp, drawings: list[dict] | None = None, view=None) -> str:
    # Calculate indicators before setting the visible range so earlier history is
    # available when panning and MA60 is correct at the start of a 3-month view.
    data = frame[['open', 'high', 'low', 'close', 'volume']].copy().sort_index()
    for period in (20, 60):
        data[f'ma{period}'] = data.close.rolling(period).mean()
    for period in (5, 20):
        data[f'vma{period}'] = data.volume.rolling(period).mean()
    data.insert(0, 'time', data.index.strftime('%Y-%m-%d'))
    payload = dict(symbol=symbol, currency=frame.attrs.get('currency', ''),
                   volumeUnit=frame.attrs.get('volume_unit', '源单位'),
                   basis=frame.attrs.get('price_basis', 'qfq'), interval=frame.attrs.get('interval', '1d'),
                   visibleStart=pd.Timestamp(visible_start).strftime('%Y-%m-%d'),
                   bars=json.loads(data.to_json(orient='records', double_precision=10)), drawings=drawings or [], view=view)
    if payload['interval'] == '1wk':
        weeks = {stamp.to_period('W-SUN'): stamp.strftime('%Y-%m-%d') for stamp in frame.index}
        payload['drawings'] = [dict(d, points=[dict(p, plot_time=weeks.get(pd.Timestamp(p['time']).to_period('W-SUN'))) for p in d['points']])
                               if d['kind'] == 'trend' else d for d in payload['drawings']]
    # JSON is inside a script element; a user-supplied symbol must not close it.
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    return _chart_template().replace('/* CHART_PAYLOAD */', encoded)


def render_daily_chart(frame: pd.DataFrame, *, symbol: str, visible_start: pd.Timestamp, annotations: ChartAnnotations | None = None) -> None:
    annotations = annotations or ChartAnnotations()
    key = f"chart_{symbol}_{frame.attrs.get('interval', '1d')}_{visible_start.date()}"
    drawings = annotations.list(symbol)
    event = _interactive_chart(document=chart_document(frame, symbol=symbol, visible_start=visible_start,
                                drawings=drawings, view=st.session_state.get(key + '_view')),
                               ack=st.session_state.get(key + '_event'), key=key, default=None)
    if st.session_state.get(key + '_error'):
        st.error(st.session_state[key + '_error'])
    if event and event.get('event_id') != st.session_state.get(key + '_event'):
        st.session_state[key + '_event'] = event.get('event_id')
        st.session_state.pop(key + '_error', None)
        try:
            if event['action'] == 'upsert':
                annotations.upsert(symbol, event['drawing'])
            elif event['action'] == 'delete':
                annotations.delete(symbol, event['ids'])
            st.session_state[key + '_view'] = event.get('view')
        except (ValueError, KeyError, TypeError) as exc:
            st.session_state[key + '_error'] = f'辅助线未保存：{exc}'
        st.rerun()
