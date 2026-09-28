from __future__ import annotations

import html

import pandas as pd
import streamlit as st

from src.data.daily_cache import DailyCache
from src.data.bar_intervals import history_start, weekly_bars
from src.market.instruments import completed_market_date, currency_for_symbol, daily_series, market_for_symbol, BENCHMARKS, INDEX_MARKETS
from src.data.watchlist import sync_watchlist
from src.visualization.daily_chart import render_daily_chart
from src.visualization.watchlist_ui import render_add_stock, render_watchlist, render_watchlist_order, MARKETS
from src.visualization.market_overview import render_benchmarks, render_valuation
from src.visualization.annotation_ui import render_annotation_editor
from src.data.chart_annotations import ChartAnnotations


@st.cache_resource
def initialize_ui() -> None:
    from src.config import ensure_project_dirs
    ensure_project_dirs()


def apply_daily_style() -> None:
    st.markdown("""<style>
      .stApp {font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', sans-serif;}
      .block-container {max-width: 1480px; padding-top: 1rem; padding-bottom: 3rem;}
      [data-testid="stHeader"] {height: 0; min-height: 0; background: transparent;}
      [data-testid="stToolbar"] {height: 0;}
      [data-testid="stExpandSidebarButton"] {position: fixed; top: 12px; left: 12px;}
      h1,h2,h3 {letter-spacing: -.035em;}
      [data-testid="stMetric"] {background: white; border: 1px solid #e5eaee;
        border-radius: 14px; padding: 14px 16px; min-height: 120px;}
      [data-testid="stMetricLabel"] {color: #70818d;}
      [data-testid="stSidebar"] {border-right: 1px solid #e5eaee;}
      .st-key-watchlist_panel button {text-align: left; min-height: 40px; padding-left: 6px; padding-right: 6px;}
      [data-testid="stAppDeployButton"], .stAppDeployButton, #MainMenu {display: none;}
      [data-testid="stPopoverBody"] {min-width: min(400px, calc(100vw - 32px));}
      .st-key-watchlist_panel [data-testid="stBaseButton-primary"] {background: #e3f1ed; color: #155d55; border-color: #a4ccc2;}
    </style>""", unsafe_allow_html=True)


@st.cache_data(ttl=30, show_spinner=False)
def _sync(symbols: tuple[str, ...], end: str) -> list[dict]:
    return sync_watchlist(symbols=list(symbols))


def render_daily_dashboard() -> None:
    apply_daily_style()
    cache = DailyCache()
    watchlist = cache.watchlist()
    instruments = {**watchlist, **BENCHMARKS}
    targets = {s: completed_market_date(s) for s in instruments}
    heading, refresh_col, settings_col = st.columns([7, 1, 1])
    heading.markdown('## 市场工作台')
    refresh = refresh_col.button('刷新', icon=':material/refresh:', use_container_width=True)
    settings_col.page_link('pages/09_settings.py', label='设置', icon=':material/settings:')
    if refresh:
        _sync.clear()
    if cache.auto_sync_enabled() or refresh:
        results = _sync(tuple(instruments), '|'.join(f'{s}:{targets[s]}' for s in instruments))
        st.session_state.daily_sync_results = results
        if any(r['状态'] != '已同步' for r in results):
            st.caption('部分行情暂未更新，当前显示上次数据。详情可在设置中查看。')
    render_benchmarks(cache)
    overview, research = st.columns([1, 3], gap='large')
    with overview, st.container(border=True, key='watchlist_panel'):
        title, add = st.columns([2.5, 1.5])
        title.markdown(f'### 自选 · {len(watchlist)}')
        with add:
            render_add_stock(cache, watchlist)
        market_filter = st.selectbox('市场', ['全部', '港股', '美股', 'A股'], key='watchlist_market', label_visibility='collapsed')
        render_watchlist_order(cache, watchlist)
        market = {'港股': 'HK', '美股': 'US', 'A股': 'CN'}.get(market_filter)
        visible = {s: n for s, n in watchlist.items() if market is None or market_for_symbol(s) == market}
        with st.container(height=620, border=False):
            symbol = render_watchlist(cache, watchlist, visible)
    with research:
        if not symbol:
            st.info('从左侧添加或选择一只股票，开始查看行情。')
            return
        end = targets[symbol]
        provider, adjust = daily_series(symbol)
        frame = cache.read(symbol, provider, adjust, history_start(end), end)
        name, interval_col, period = st.columns([2, 1, 1.3])
        name.markdown(f'### {html.escape(instruments[symbol])}')
        name.caption(f'{symbol} · {MARKETS[market_for_symbol(symbol)]}')
        interval = interval_col.segmented_control('周期', ['日线', '周线'], default='日线', key='chart_interval') or '日线'
        window = period.selectbox('观察区间', ['3个月', '6个月', '1年', '3年', '5年'], key='chart_window')
        if frame.empty:
            st.info('暂无行情，请稍后点击刷新。')
            return
        if interval == '周线':
            frame = weekly_bars(frame, as_of=end)
        latest = frame.iloc[-1]
        previous = frame.close.iloc[-2] if len(frame) > 1 else None
        change = (latest.close / previous - 1) * 100 if previous else None
        quote = st.columns([1.4, 1, 1, 1])
        quote[0].metric(f"{'周收盘' if interval == '周线' else '收盘'} · {frame.attrs.get('currency', currency_for_symbol(symbol))}", f'{latest.close:,.2f}',
                        f'{change:+.2f}%' if change is not None else None, delta_color='inverse')
        prefix = '周' if interval == '周线' else ''
        quote[1].metric(prefix + '开盘', f'{latest.open:,.2f}')
        quote[2].metric(prefix + '最高', f'{latest.high:,.2f}')
        quote[3].metric(prefix + '最低', f'{latest.low:,.2f}')
        partial = ' · 本周未结束' if interval == '周线' and latest.is_partial else ''
        basis = '指数点位' if symbol in INDEX_MARKETS else '前复权'
        st.caption(f"截至 {frame.index[-1].date()} · {interval}{partial} · {basis} · 红涨绿跌")
        render_valuation(symbol, cache, refresh=cache.auto_sync_enabled() or refresh)
        months = {'3个月': 3, '6个月': 6, '1年': 12, '3年': 36, '5年': 60}[window]
        annotations = ChartAnnotations(cache)
        render_daily_chart(frame, symbol=symbol, visible_start=pd.Timestamp(end) - pd.DateOffset(months=months), annotations=annotations)
        render_annotation_editor(symbol, annotations)
