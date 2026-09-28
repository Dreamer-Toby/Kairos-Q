from datetime import datetime
import streamlit as st

from src.data.bar_intervals import history_start
from src.data.quote_snapshot import snapshot
from src.market.instruments import BENCHMARKS, completed_market_date, daily_series


def render_benchmarks(cache) -> None:
    for column, (symbol, name) in zip(st.columns(len(BENCHMARKS)), BENCHMARKS.items()):
        end = completed_market_date(symbol)
        frame = cache.read(symbol, *daily_series(symbol), history_start(end), end)
        with column:
            if st.button(name, key='benchmark_' + symbol, use_container_width=True,
                         type='primary' if st.session_state.get('daily_selected') == symbol else 'secondary'):
                st.session_state.daily_selected = symbol
                st.rerun()
            if frame.empty:
                st.caption('暂无行情')
            else:
                last = frame.close.iloc[-1]
                change = (last / frame.close.iloc[-2] - 1) * 100 if len(frame) > 1 else 0
                color = 'red' if change > 0 else 'green'
                st.markdown(f'**{last:,.2f}**　:{color}[{change:+.2f}%]')


def render_valuation(symbol, cache, refresh=True) -> None:
    data = snapshot(symbol, cache, refresh=refresh)
    if not data:
        return
    fields = [('市盈率 TTM', 'pe_ttm'), ('预期市盈率', 'pe_forward'), ('市净率', 'pb'), ('市值', 'market_cap'), ('股息率', 'dividend_yield')]
    cells = st.columns(len(fields))
    for cell, (label, field) in zip(cells, fields):
        value = data.get(field)
        text = '—' if value is None else f'{value:,.2f}'
        if value is not None and field == 'market_cap':
            text = f'{value / 100_000_000:,.1f} 亿 {data.get("currency") or ""}'
        if value is not None and field == 'dividend_yield':
            text += '%'
        cell.caption(label)
        cell.markdown(f'**{text}**')
    stamp = data.get('fetched_at')
    date_text = datetime.fromisoformat(stamp).astimezone().strftime('%Y-%m-%d %H:%M') if stamp else '暂未获取'
    st.caption(f'最新估值 · {date_text}' + (' · 更新暂不可用，保留上次资料' if data.get('error') else ''))
