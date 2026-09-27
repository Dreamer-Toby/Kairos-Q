from __future__ import annotations

from datetime import timedelta
import html

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from src.data.daily_cache import DailyCache, completed_daily_date
from src.data.symbol_utils import akshare_provider_id_for_symbol, detect_asset_type, AssetType
from src.data.watchlist import sync_watchlist


@st.cache_resource
def initialize_ui() -> None:
    from src.config import ensure_project_dirs
    ensure_project_dirs()


def apply_daily_style() -> None:
    st.markdown("""<style>
      .stApp {font-family: -apple-system, BlinkMacSystemFont, 'PingFang SC', sans-serif;}
      .block-container {max-width: 1480px; padding-top: 2.5rem; padding-bottom: 3rem;}
      h1,h2,h3 {letter-spacing: -.035em;}
      [data-testid="stMetric"] {background: white; border: 1px solid #e5eaee;
        border-radius: 14px; padding: 18px 20px;}
      [data-testid="stMetricLabel"] {color: #70818d;}
      [data-testid="stSidebar"] {border-right: 1px solid #e5eaee;}
      .daily-kicker {color: #19766a; font-size: .75rem; letter-spacing: .17em; font-weight: 650;}
      .daily-hero {border-bottom: 1px solid #dde5e9; padding-bottom: 22px; margin-bottom: 24px;}
      .daily-hero h1 {font-size: 2.8rem; margin: 8px 0; padding: 0;}
      .daily-hero p {color: #70818d; margin: 8px 0 0;}
    </style>""", unsafe_allow_html=True)


@st.cache_data(ttl=3600, show_spinner=False)
def _sync(symbols: tuple[str, ...], end: str) -> list[dict]:
    from datetime import date
    return sync_watchlist(symbols=list(symbols), end=date.fromisoformat(end))


def render_daily_dashboard() -> None:
    apply_daily_style()
    cache = DailyCache()
    watchlist = cache.watchlist()
    end = completed_daily_date()
    start = end - timedelta(days=364)
    st.markdown("""<div class="daily-hero">
      <span class="daily-kicker">KAIROS / DAILY RESEARCH</span>
      <h1>把视野，放到每一天。</h1>
      <p>自选观察 · 日线研究 · 本地缓存</p>
    </div>""", unsafe_allow_html=True)
    with st.sidebar:
        st.markdown("### Kairos 日线工作台")
        st.caption("日线模式 · 盘中与分钟功能已关闭")
        with st.form("watchlist_editor"):
            text = st.text_area("自选列表", "\n".join(f"{s} {n}" for s, n in watchlist.items()), height=220,
                                help="每行一个六位代码，可在空格后填写名称。默认列表可直接替换。")
            saved = st.form_submit_button("保存自选", use_container_width=True)
        if saved:
            items = {}
            for line in text.splitlines():
                parts = line.strip().split(maxsplit=1)
                if parts:
                    items[parts[0]] = parts[1] if len(parts) > 1 else parts[0]
            try:
                cache.save_watchlist(items)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        st.caption("历史数据长期复用；首次同步最近 365 个自然日。")
        auto = st.toggle("自动同步自选日线", value=True, help="进入工作台时补齐数据。同一区间读缓存，不轮询实时报价。")
        refresh = st.button("同步新增日线", use_container_width=True)
        if refresh:
            _sync.clear()
        st.page_link("pages/01_backtest.py", label="运行日频回测", icon="↗️")
        st.page_link("pages/07_data_management.py", label="数据与缓存管理", icon="🗂️")
    if watchlist and (auto or refresh):
        with st.spinner("正在检查自选缓存，只请求缺失区间…"):
            results = _sync(tuple(watchlist), end.isoformat())
        errors = [r for r in results if r["状态"] != "已同步"]
        if errors:
            st.warning(f"{len(errors)} 个标的同步未完成。下方仍可查看已有缓存。")
            with st.expander("查看同步详情"):
                st.dataframe(pd.DataFrame(results), hide_index=True, use_container_width=True)
    summary = cache.summary()
    selected_summary = summary[summary.symbol.isin(watchlist)] if not summary.empty else summary
    metrics = st.columns(4)
    metrics[0].metric("自选标的", f"{len(watchlist):02d}")
    metrics[1].metric("本地日线", f"{int(selected_summary.rows.sum()) if not selected_summary.empty else 0:,}")
    metrics[2].metric("缓存占用", f"{cache.size_bytes() / 1024 / 1024:.2f} MB")
    latest_date = selected_summary.end.max() if not selected_summary.empty else None
    metrics[3].metric("最新缓存日期", latest_date[5:].replace("-", "/") if latest_date else "—",
                      help=latest_date or "尚无数据")
    st.caption(f"同步目标 {end} · 上海时间 18:00 后纳入当天日线；实际可用日期见下表。")
    if not watchlist:
        st.info("在左侧添加自选标的，开始建立日线资料库。")
        return
    st.markdown("### 自选观察")
    frames, rows = {}, []
    for symbol, name in watchlist.items():
        adjust = "none" if detect_asset_type(symbol) == AssetType.INDEX else "qfq"
        frame = cache.read(symbol, akshare_provider_id_for_symbol(symbol), adjust, start, end)
        frames[symbol] = frame
        latest = frame.iloc[-1] if not frame.empty else pd.Series(dtype=float)
        pct = latest.get("pct_change")
        if pct is None and len(frame) > 1:
            pct = (frame.close.iloc[-1] / frame.close.iloc[-2] - 1) * 100
        rows.append({"代码": symbol, "名称": name, "收盘": latest.get("close"), "涨跌幅 %": pct,
                     "成交额": latest.get("amount"), "换手率 %": latest.get("turnover_rate"),
                     "最新交易日": str(frame.index[-1].date()) if not frame.empty else "尚未缓存"})
    table = pd.DataFrame(rows)
    for field in ["收盘", "涨跌幅 %", "成交额", "换手率 %"]:
        table[field] = pd.to_numeric(table[field], errors="coerce")
    st.dataframe(table, hide_index=True, use_container_width=True,
                 column_config={k: st.column_config.NumberColumn(format="%.2f") for k in ["收盘", "涨跌幅 %", "成交额", "换手率 %"]})
    left, right = st.columns([3, 1])
    symbol = left.selectbox("研究标的", list(watchlist), format_func=lambda s: f"{s} · {watchlist[s]}")
    window = right.segmented_control("观察区间", ["3个月", "6个月", "1年"], default="1年")
    frame = frames[symbol]
    if frame.empty:
        st.info("暂无日线数据。同步成功后，这里会显示价格、均线与成交量。")
        return
    days = {"3个月": 90, "6个月": 180, "1年": 365}[window or "1年"]
    chart_frame = frame.loc[pd.Timestamp(end - timedelta(days=days - 1)):]
    st.markdown(f"### {html.escape(watchlist[symbol])}")
    st.caption("前复权价格（指数不复权） · 红涨绿跌 · MA20 / MA60")
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[.78, .22], vertical_spacing=.04)
    fig.add_trace(go.Candlestick(x=chart_frame.index, open=chart_frame.open, high=chart_frame.high,
                                 low=chart_frame.low, close=chart_frame.close, name="日线",
                                 increasing_line_color="#ce635d", decreasing_line_color="#19766a"), row=1, col=1)
    for period, color in [(20, "#d9a34b"), (60, "#647ba6")]:
        ma = frame.close.rolling(period).mean().reindex(chart_frame.index)
        fig.add_trace(go.Scatter(x=chart_frame.index, y=ma, name=f"MA{period}", line=dict(color=color, width=1.5)), row=1, col=1)
    colors = ["#ce635d" if c >= o else "#19766a" for c, o in zip(chart_frame.close, chart_frame.open)]
    fig.add_trace(go.Bar(x=chart_frame.index, y=chart_frame.volume, name="成交量", marker_color=colors, opacity=.6), row=2, col=1)
    fig.update_layout(height=500, margin=dict(l=10, r=10, t=15, b=10), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="white", xaxis_rangeslider_visible=False, legend=dict(orientation="h", y=1.08),
                      font=dict(family="-apple-system, PingFang SC, sans-serif", color="#627480"))
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="#edf0f3", side="right")
    st.plotly_chart(fig, use_container_width=True)
    with st.expander("完整日线与字段说明"):
        st.caption("开高低收、成交量、成交额、振幅、涨跌幅、涨跌额、换手率；昨收及交易状态在源数据提供时保留。百分数字段使用百分点。缺失字段不虚构；ETF/股票成交量沿用数据源的手数，指数沿用源单位。")
        st.dataframe(frame.sort_index(ascending=False), use_container_width=True)
        st.download_button("导出日线 CSV", frame.to_csv().encode("utf-8-sig"), f"{symbol}_daily.csv", "text/csv")
