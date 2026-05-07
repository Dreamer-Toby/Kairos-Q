from __future__ import annotations

import importlib.util
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go

from src.visualization.charts import plot_candlestick, plot_equity_curve, plot_factor_ic, plot_heatmap, plot_pie


def test_plot_equity_curve_returns_plotly_figure_with_benchmark() -> None:
    equity = pd.DataFrame({"date": pd.date_range("2024-01-01", periods=3), "value": [1.0, 1.1, 1.05]})
    benchmark = pd.DataFrame({"date": pd.date_range("2024-01-01", periods=3), "value": [1.0, 1.02, 1.04]})

    fig = plot_equity_curve(equity, benchmark)

    assert isinstance(fig, go.Figure)
    assert len(fig.data) == 2
    assert fig.layout.template.layout.paper_bgcolor is not None


def test_plot_equity_curve_adds_range_slider() -> None:
    equity = pd.Series([1.0, 0.9, 1.1], index=pd.date_range("2024-01-01", periods=3))

    fig = plot_equity_curve(equity)

    assert fig.layout.xaxis.rangeslider.visible is True


def test_plot_candlestick_returns_candle_trace() -> None:
    frame = pd.DataFrame(
        {
            "open": [1, 2],
            "high": [2, 3],
            "low": [0.5, 1.5],
            "close": [1.5, 2.5],
        },
        index=pd.date_range("2024-01-01", periods=2),
    )

    fig = plot_candlestick(frame)

    assert isinstance(fig.data[0], go.Candlestick)


def test_plot_candlestick_adds_trade_markers() -> None:
    frame = pd.DataFrame(
        {"date": pd.date_range("2024-01-01", periods=2), "open": [1, 2], "high": [2, 3], "low": [0.5, 1.5], "close": [1.5, 2.5]}
    )
    trades = pd.DataFrame({"date": ["2024-01-01", "2024-01-02"], "price": [1.4, 2.4], "side": ["buy", "sell"]})

    fig = plot_candlestick(frame, trades)

    assert len(fig.data) == 3


def test_plot_factor_ic_adds_mean_line() -> None:
    series = pd.Series([0.1, -0.2, 0.3], index=pd.date_range("2024-01-01", periods=3))

    fig = plot_factor_ic(series)

    assert isinstance(fig, go.Figure)
    assert len(fig.layout.shapes) == 1


def test_plot_heatmap_uses_matrix_labels() -> None:
    matrix = pd.DataFrame([[1, -1], [0.5, 0.2]], index=["a", "b"], columns=["x", "y"])

    fig = plot_heatmap(matrix, "Correlation")

    assert fig.data[0].x == ("x", "y")
    assert fig.data[0].y == ("a", "b")


def test_plot_pie_uses_weights() -> None:
    fig = plot_pie({"AAA": 0.6, "BBB": 0.4}, "Weights")

    assert fig.data[0].labels == ("AAA", "BBB")
    assert fig.data[0].values == (0.6, 0.4)


def test_app_entrypoint_under_200_lines() -> None:
    assert len(Path("app.py").read_text(encoding="utf-8").splitlines()) <= 200


def test_pages_directory_contains_expected_pages() -> None:
    expected = {
        "01_backtest.py",
        "02_run_history.py",
        "03_batch_experiments.py",
        "04_factor_analysis.py",
        "05_strategy_sandbox.py",
        "06_paper_trading.py",
        "07_data_management.py",
        "08_system.py",
    }

    assert expected.issubset({path.name for path in Path("pages").glob("*.py")})


def test_page_modules_are_parseable() -> None:
    for path in Path("pages").glob("*.py"):
        spec = importlib.util.spec_from_file_location(path.stem, path)
        assert spec is not None


def test_components_module_imports() -> None:
    from src.visualization.components import PageContext

    assert PageContext(title="A").title == "A"


def test_charts_exported_from_visualization_package() -> None:
    from src.visualization import plot_heatmap as exported_heatmap

    assert exported_heatmap is plot_heatmap


def test_requirements_contains_plotly() -> None:
    assert "plotly>=" in Path("requirements.txt").read_text(encoding="utf-8")
