from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go


def plot_equity_curve(equity: pd.Series) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=equity.index,
            y=equity.values,
            mode="lines",
            name="组合净值",
            line={"color": "#2563eb", "width": 2},
        )
    )
    fig.update_layout(
        title="净值曲线",
        xaxis_title="日期",
        yaxis_title="组合市值",
        hovermode="x unified",
        margin={"l": 40, "r": 20, "t": 50, "b": 40},
    )
    return fig


def plot_equity_comparison(strategy_equity: pd.Series, benchmark_equity: pd.Series) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=strategy_equity.index,
            y=strategy_equity.values,
            mode="lines",
            name="策略净值",
            line={"color": "#2563eb", "width": 2},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=benchmark_equity.index,
            y=benchmark_equity.values,
            mode="lines",
            name="Benchmark",
            line={"color": "#16a34a", "width": 2},
        )
    )
    fig.update_layout(
        title="策略与 Benchmark 净值对比",
        xaxis_title="日期",
        yaxis_title="组合市值",
        hovermode="x unified",
        margin={"l": 40, "r": 20, "t": 50, "b": 40},
    )
    return fig


def plot_excess_return_curve(excess_return: pd.Series) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=excess_return.index,
            y=excess_return.values,
            mode="lines",
            name="超额收益",
            line={"color": "#7c3aed", "width": 2},
        )
    )
    fig.update_layout(
        title="超额收益曲线",
        xaxis_title="日期",
        yaxis_title="超额收益",
        yaxis_tickformat=".1%",
        hovermode="x unified",
        margin={"l": 40, "r": 20, "t": 50, "b": 40},
    )
    return fig


def plot_multi_run_curve(frame: pd.DataFrame, *, title: str, yaxis_title: str, percent: bool = False) -> go.Figure:
    fig = go.Figure()
    if not frame.empty and "date" in frame.columns:
        x_values = pd.to_datetime(frame["date"])
        for column in [column for column in frame.columns if column != "date"]:
            fig.add_trace(
                go.Scatter(
                    x=x_values,
                    y=pd.to_numeric(frame[column], errors="coerce"),
                    mode="lines",
                    name=str(column),
                )
            )
    fig.update_layout(
        title=title,
        xaxis_title="日期",
        yaxis_title=yaxis_title,
        yaxis_tickformat=".1%" if percent else None,
        hovermode="x unified",
        margin={"l": 40, "r": 20, "t": 50, "b": 40},
    )
    return fig


def plot_drawdown_curve(drawdown: pd.Series) -> go.Figure:
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=drawdown.index,
            y=drawdown.values,
            mode="lines",
            fill="tozeroy",
            name="回撤",
            line={"color": "#dc2626", "width": 1.8},
        )
    )
    fig.update_layout(
        title="回撤曲线",
        xaxis_title="日期",
        yaxis_title="回撤",
        yaxis_tickformat=".1%",
        hovermode="x unified",
        margin={"l": 40, "r": 20, "t": 50, "b": 40},
    )
    return fig


def plot_monthly_returns(monthly_returns: pd.DataFrame) -> go.Figure:
    fig = go.Figure()
    if not monthly_returns.empty:
        labels = monthly_returns["year"].astype(str) + "-" + monthly_returns["month"].astype(str).str.zfill(2)
        colors = ["#16a34a" if value >= 0 else "#dc2626" for value in monthly_returns["return"]]
        fig.add_trace(
            go.Bar(
                x=labels,
                y=monthly_returns["return"],
                marker_color=colors,
                name="月度收益",
            )
        )
    fig.update_layout(
        title="月度收益",
        xaxis_title="月份",
        yaxis_title="收益率",
        yaxis_tickformat=".1%",
        hovermode="x unified",
        margin={"l": 40, "r": 20, "t": 50, "b": 80},
    )
    return fig
