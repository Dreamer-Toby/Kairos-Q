from __future__ import annotations

import pandas as pd
import streamlit as st

from src.data.daily_cache import DailyCache
from src.data.bar_intervals import history_start, weekly_bars
from src.market.instruments import completed_market_date, daily_series, BENCHMARKS
from src.visualization.daily_dashboard import apply_daily_style, _sync, render_daily_dashboard


def render_daily_settings() -> None:
    apply_daily_style()
    title, back = st.columns([8, 1])
    title.markdown('## 设置')
    back.page_link(st.Page(render_daily_dashboard, title='日线工作台', default=True), label='工作台', icon=':material/arrow_back:')
    section = st.segmented_control('设置分类', ['行情与同步', '数据工具', '日志与系统'], default='行情与同步')
    if section == '数据工具':
        from src.visualization.streamlit_app import _render_data_manager
        _render_data_manager()
        return
    if section == '日志与系统':
        from src.visualization.streamlit_app import _render_system_management
        _render_system_management()
        with st.expander('开源组件'):
            st.caption('TradingView Lightweight Charts™ · Copyright (с) 2025 [TradingView, Inc.](https://www.tradingview.com/)')
        return
    cache = DailyCache()
    watchlist = cache.watchlist()
    st.subheader('更新偏好')
    auto = st.toggle('进入工作台时自动更新行情', value=cache.auto_sync_enabled(), key='daily_auto_sync')
    if auto != cache.auto_sync_enabled():
        cache.set_auto_sync(auto)
    st.caption('补齐最近 5 年（起点延伸至周一），之后只补缺失区间；日线与周线复用同一份缓存，切换周期不额外请求行情。')
    if st.button('同步全部自选', key='settings_sync'):
        _sync.clear()
        with st.spinner('正在同步…'):
            symbols = list(dict.fromkeys([*watchlist, *BENCHMARKS]))
            st.session_state.daily_sync_results = _sync(tuple(symbols), '|'.join(f'{s}:{completed_market_date(s)}' for s in symbols))
    st.subheader('本地资料库')
    summary = cache.summary()
    metrics = st.columns(3)
    metrics[0].metric('自选标的', len(watchlist))
    metrics[1].metric('本地日线', f'{int(summary.rows.sum()) if not summary.empty else 0:,}')
    metrics[2].metric('缓存占用', f'{cache.size_bytes() / 1_000_000:.2f} MB')
    with st.expander('每股缓存预算'):
        st.caption('每股 10 MB（10,000,000 字节），合计所有数据源与复权序列。按记录字节及每行 256 字节索引开销预留计算；共享 SQLite 文件大小另计。超过预算时拒绝本次写入并保留原缓存。')
        st.dataframe(pd.DataFrame([{'标的': s, '名称': n, '预算占用 MB': round(cache.symbol_size_bytes(s) / 1_000_000, 3), '上限 MB': 10} for s, n in watchlist.items()]), hide_index=True, use_container_width=True)
    with st.expander('同步详情与错误记录'):
        results = st.session_state.get('daily_sync_results', [])
        if results:
            st.dataframe(pd.DataFrame(results), hide_index=True, use_container_width=True)
        with cache.connect() as con:
            failures = pd.read_sql_query('SELECT symbol AS 标的, retry_after AS 可重试时间, error AS 原因 FROM failures', con)
            snapshot_failures = pd.read_sql_query('SELECT symbol AS 标的, retry_after AS 可重试时间, error AS 原因 FROM quote_snapshots WHERE error IS NOT NULL', con)
        if not failures.empty:
            st.dataframe(failures, hide_index=True, use_container_width=True)
        if not snapshot_failures.empty:
            st.dataframe(snapshot_failures, hide_index=True, use_container_width=True)
        if st.session_state.get('stock_search_error'):
            st.code(st.session_state.stock_search_error, language='text')
        if not results and failures.empty and snapshot_failures.empty and not st.session_state.get('stock_search_error'):
            st.caption('暂无错误记录。')
    with st.expander('数据源、复权与更新规则'):
        st.write('港美股：Yahoo / yfinance；A 股：AKShare。日线以标的、来源、复权方式和日期为键，保存在 SQLite WAL 缓存中。')
        st.write('大盘：纳斯达克综合、QQQ、SPY、恒生使用 Yahoo；恒生科技使用新浪 HSTECH 指数，不以 ETF 替代。新浪接口只提供整段历史，缓存缺口触发一次请求后仅保存所需区间；其余支持日期范围的接口只请求缺口。指数按点位展示，不作为可交易股票。')
        st.write('估值资料为 Yahoo 最新快照，缓存 24 小时，失败冷却 30 秒。TTM/预期市盈率、市净率、市值、股息率等可能缺失，显示 —；获取时间不是财报日期，不回填成过去每天的基本面。ADR 或跨币种公司的 EPS、PB 采用源口径，未自行换算。')
        st.write('成交量均线为 5/20 根 K 线的平均成交量，周线下按周计算。辅助线在股票的当前价格口径下保存，日／周共用，刷新和重启保留。存储的价格不自动随以后复权变更而平移，除权后应核对。')
        st.write('港股按香港时区、美股按纽约时区，当地 18:00 后纳入当天日线；美国夏令时自动处理。失败冷却和页面同步结果缓存均为 30 秒，不定时轮询。')
        st.write('港美股默认采用 Yahoo 分红与拆股调整价格，同时保留源 OHLC、调整后收盘价、分红、拆股、币种和成交量。Yahoo 的未复权选项仍包含拆股调整，不提供后复权。')
        st.write('港美股成交量单位为股；A 股沿用源接口单位。缺失的成交额、换手率等字段不估算。百分比字段以百分点表示。')
        st.caption('分钟模式关闭。港美股回测当前支持单币种研究，尚不提供跨币种组合换算和完整本地交易约束。')
        st.write('周线由本地日线按周一至周五汇总：首日开盘、最高价、最低价、末日收盘，成交量、成交额、分红和资本收益求和，拆股比例连乘；复权收盘取末日。周涨跌幅和振幅按上一周收盘重算。MA20/MA60 在周线下代表 20/60 周。')
        st.write('周线以该周最后一个实际交易日标记，未到周五的当前周标为未结束。每日涨跌停、停牌状态等仍完整保留在日线中；换手率仅提供每日换手率之和（turnover_rate_sum），不冒充去重后的周换手率。缺失字段不补造。')
    with st.expander('完整行情与导出'):
        instruments = {**watchlist, **BENCHMARKS}
        if not instruments:
            st.caption('添加自选后可查看完整数据。')
        else:
            symbol = st.selectbox('标的', list(instruments), format_func=lambda s: f'{instruments[s]} · {s}')
            end = completed_market_date(symbol)
            provider, adjust = daily_series(symbol)
            frame = cache.read(symbol, provider, adjust, history_start(end), end)
            interval = st.radio('导出周期', ['日线', '周线'], horizontal=True)
            if interval == '周线':
                frame = weekly_bars(frame, as_of=end)
            st.dataframe(frame.sort_index(ascending=False), use_container_width=True)
            suffix = 'weekly' if interval == '周线' else 'daily'
            st.download_button(f'导出{interval} CSV', frame.to_csv().encode('utf-8-sig'), f'{symbol}_{suffix}.csv', 'text/csv')
    with st.expander('完整估值资料'):
        from src.data.quote_snapshot import snapshot
        if watchlist:
            symbol = st.selectbox('估值标的', list(watchlist), format_func=lambda s: f'{watchlist[s]} · {s}')
            st.json(snapshot(symbol, cache, refresh=False))
    with st.expander('Agent 画线接口'):
        from pathlib import Path
        from src.agent.chart import help
        st.code(help(), language='text')
        skill = Path(__file__).resolve().parents[2] / 'skills/kairos-chart/SKILL.md'
        st.download_button('下载 Agent Skill', skill.read_text(), 'SKILL.md', 'text/markdown')
