from __future__ import annotations

import logging
import streamlit as st

from src.data.daily_cache import DailyCache
from src.data.instrument_search import local_matches, search_instruments
from src.market.instruments import BENCHMARKS

MARKETS = {'HK': '港股', 'US': '美股', 'CN': 'A股'}


@st.cache_data(ttl=30, show_spinner=False)
def _search(query: str) -> tuple[list[dict], str]:
    try:
        return search_instruments(query), ''
    except Exception as exc:
        logging.getLogger(__name__).warning('Instrument search failed: %s', exc)
        return [], str(exc)


def render_add_stock(cache: DailyCache, watchlist: dict[str, str]) -> None:
    with st.popover('＋', help='添加自选', use_container_width=True):
        st.markdown('**添加自选**')
        with st.form('stock_search', border=False):
            query = st.text_input('搜索股票', placeholder='公司名称或代码，如 苹果 / AAPL', max_chars=80)
            submitted = st.form_submit_button('搜索', use_container_width=True)
        if submitted:
            if query.strip():
                matches = local_matches(query, watchlist)
                error = ''
                if not matches:
                    with st.spinner('正在搜索…'):
                        matches, error = _search(query.strip().upper())
                st.session_state.stock_search_result = matches
                st.session_state.stock_search_error = error
            else:
                st.session_state.stock_search_result = []
                st.session_state.stock_search_error = ''
        if st.session_state.get('stock_search_error'):
            st.info('搜索暂时不可用，请稍后重试。')
        elif st.session_state.get('stock_search_result') == []:
            st.info('没有找到匹配的股票，可尝试英文名称或股票代码。')
        for item in st.session_state.get('stock_search_result', []):
            info, action = st.columns([3, 1])
            info.write(item['name'])
            info.caption(f"{item['symbol']} · {MARKETS[item['market']]}")
            present = item['symbol'] in watchlist
            if action.button('已添加' if present else '添加', key='add_' + item['symbol'], disabled=present,
                             help='添加 ' + item['name']):
                # Re-read before writing so another open page's edits are retained.
                current = cache.watchlist()
                current[item['symbol']] = item['name']
                cache.save_watchlist(current)
                st.session_state.daily_selected = item['symbol']
                st.session_state.watchlist_market = '全部'
                st.toast(f"已添加 {item['name']}")
                st.rerun()


def render_watchlist(cache: DailyCache, watchlist: dict[str, str], visible: dict[str, str]) -> str | None:
    if st.session_state.get('daily_selected') not in visible and st.session_state.get('daily_selected') not in BENCHMARKS:
        st.session_state.daily_selected = next(iter(visible), None)
    pins = cache.pinned_symbols()
    for symbol, name in visible.items():
        stock, remove = st.columns([5, 1], gap='small')
        label = name if len(name) <= 14 else name[:14] + '…'
        if symbol in pins:
            label = '★ ' + label
        if stock.button(f'{label} · {symbol}', help=f'{name} · {symbol}', key='select_' + symbol, use_container_width=True,
                        type='primary' if symbol == st.session_state.daily_selected else 'secondary'):
            st.session_state.daily_selected = symbol
            st.rerun()
        if remove.button('−', key='remove_' + symbol, help=f'移除 {name}', use_container_width=True):
            current = cache.watchlist()
            current.pop(symbol, None)
            cache.save_watchlist(current)
            st.toast(f'已移除 {name}')
            st.rerun()
    if not visible:
        st.caption('还没有自选，点击 ＋ 添加。' if not watchlist else '此市场暂无自选。')
    return st.session_state.daily_selected


def render_watchlist_order(cache: DailyCache, watchlist: dict[str, str]) -> None:
    with st.popover('排序与置顶', use_container_width=True):
        if not watchlist:
            st.caption('添加股票后可调整顺序。')
            return
        symbol = st.selectbox('调整股票', list(watchlist), format_func=lambda s: f'{watchlist[s]} · {s}', key='order_symbol')
        pins = cache.pinned_symbols()
        pinned = symbol in pins
        if st.button('取消置顶' if pinned else '置顶', key='pin_stock', use_container_width=True):
            cache.pin_symbol(symbol, not pinned)
            st.rerun()
        group = [s for s in watchlist if (s in pins) == pinned]
        up, down = st.columns(2)
        if up.button('↑ 上移', disabled=group.index(symbol) == 0, use_container_width=True):
            cache.move_symbol(symbol, -1)
            st.rerun()
        if down.button('↓ 下移', disabled=group.index(symbol) == len(group)-1, use_container_width=True):
            cache.move_symbol(symbol, 1)
            st.rerun()
