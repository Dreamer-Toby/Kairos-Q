from __future__ import annotations

from typing import Mapping

import pandas as pd
import plotly.graph_objects as go


PLOTLY_TEMPLATE = "plotly_dark"
UP_COLOR = "#22c55e"
DOWN_COLOR = "#ef4444"
LINE_PRIMARY = "#38bdf8"
LINE_SECONDARY = "#f59e0b"


def plot_equity_curve(equity_df: pd.DataFrame | pd.Series, benchmark_df: pd.DataFrame | pd.Series | None = None) -> go.Figure:
    equity = _series_from_equity(equity_df, preferred=["value", "equity", "nav", "close"])
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=equity.index, y=equity.values, mode="lines", name="Strategy", line={"color": LINE_PRIMARY, "width": 2}))
    if benchmark_df is not None:
        benchmark = _series_from_equity(benchmark_df, preferred=["benchmark", "value", "equity", "close"])
        fig.add_trace(go.Scatter(x=benchmark.index, y=benchmark.values, mode="lines", name="Benchmark", line={"color": LINE_SECONDARY, "width": 2}))
    drawdown = _drawdown(equity)
    if not drawdown.empty:
        worst_date = drawdown.idxmin()
        fig.add_vrect(x0=worst_date, x1=worst_date, fillcolor=DOWN_COLOR, opacity=0.25, line_width=0, annotation_text="Max DD")
    fig.update_layout(template=PLOTLY_TEMPLATE, title="Equity Curve", hovermode="x unified", xaxis_title="Date", yaxis_title="Value")
    fig.update_xaxes(rangeslider={"visible": True})
    return fig


def plot_candlestick(ohlcv_df: pd.DataFrame, trades_df: pd.DataFrame | None = None) -> go.Figure:
    data = ohlcv_df.copy()
    if "date" in data.columns:
        x_values = pd.to_datetime(data["date"])
    else:
        x_values = pd.to_datetime(data.index)
    fig = go.Figure(
        data=[
            go.Candlestick(
                x=x_values,
                open=pd.to_numeric(data["open"], errors="coerce"),
                high=pd.to_numeric(data["high"], errors="coerce"),
                low=pd.to_numeric(data["low"], errors="coerce"),
                close=pd.to_numeric(data["close"], errors="coerce"),
                increasing_line_color=UP_COLOR,
                decreasing_line_color=DOWN_COLOR,
                name="OHLC",
            )
        ]
    )
    if trades_df is not None and not trades_df.empty:
        _add_trade_markers(fig, trades_df)
    fig.update_layout(template=PLOTLY_TEMPLATE, title="Candlestick", hovermode="x unified", xaxis_title="Date", yaxis_title="Price")
    return fig


def plot_factor_ic(ic_series: pd.Series | pd.DataFrame) -> go.Figure:
    series = ic_series.iloc[:, 0] if isinstance(ic_series, pd.DataFrame) else ic_series
    series = pd.Series(series).dropna()
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=series.index, y=series.values, mode="lines+markers", name="IC", line={"color": LINE_PRIMARY}))
    mean_value = float(series.mean()) if not series.empty else 0.0
    fig.add_hline(y=mean_value, line_dash="dash", line_color=LINE_SECONDARY, annotation_text=f"Mean {mean_value:.3f}")
    fig.update_layout(template=PLOTLY_TEMPLATE, title="Factor IC", hovermode="x unified", xaxis_title="Date", yaxis_title="IC")
    return fig


def plot_heatmap(matrix_df: pd.DataFrame, title: str) -> go.Figure:
    matrix = matrix_df.copy()
    fig = go.Figure(
        data=[
            go.Heatmap(
                z=matrix.to_numpy(dtype=float) if not matrix.empty else [],
                x=matrix.columns.tolist(),
                y=matrix.index.tolist(),
                colorscale="RdBu",
                zmid=0,
                colorbar={"title": title},
            )
        ]
    )
    fig.update_layout(template=PLOTLY_TEMPLATE, title=title)
    return fig


def plot_pie(weights_dict: Mapping[str, float], title: str) -> go.Figure:
    labels = list(weights_dict)
    values = [float(weights_dict[label]) for label in labels]
    fig = go.Figure(data=[go.Pie(labels=labels, values=values, hole=0.35)])
    fig.update_layout(template=PLOTLY_TEMPLATE, title=title)
    return fig


def _series_from_equity(frame: pd.DataFrame | pd.Series, *, preferred: list[str]) -> pd.Series:
    if isinstance(frame, pd.Series):
        series = frame.copy()
    else:
        data = frame.copy()
        if "date" in data.columns:
            data["date"] = pd.to_datetime(data["date"], errors="coerce")
            data = data.dropna(subset=["date"]).set_index("date")
        column = next((item for item in preferred if item in data.columns), data.columns[0] if len(data.columns) else None)
        series = data[column] if column is not None else pd.Series(dtype=float)
    series = pd.to_numeric(series, errors="coerce").dropna()
    series.index = pd.to_datetime(series.index, errors="coerce")
    return series.dropna()


def _drawdown(equity: pd.Series) -> pd.Series:
    if equity.empty:
        return pd.Series(dtype=float)
    peaks = equity.cummax()
    return equity / peaks - 1.0


def _add_trade_markers(fig: go.Figure, trades: pd.DataFrame) -> None:
    data = trades.copy()
    date_col = "date" if "date" in data.columns else "executed_date" if "executed_date" in data.columns else None
    price_col = "price" if "price" in data.columns else "filled_price" if "filled_price" in data.columns else None
    if date_col is None or price_col is None:
        return
    data[date_col] = pd.to_datetime(data[date_col], errors="coerce")
    data[price_col] = pd.to_numeric(data[price_col], errors="coerce")
    side = data.get("side", data.get("direction", pd.Series([""] * len(data)))).astype(str).str.lower()
    for label, marker, color in [("buy", "triangle-up", UP_COLOR), ("sell", "triangle-down", DOWN_COLOR)]:
        rows = data[side.str.contains(label, na=False)]
        if rows.empty:
            continue
        fig.add_trace(go.Scatter(x=rows[date_col], y=rows[price_col], mode="markers", name=label.upper(), marker={"symbol": marker, "size": 11, "color": color}))
