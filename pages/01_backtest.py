from __future__ import annotations

from src.visualization.daily_dashboard import initialize_ui, apply_daily_style
from src.visualization.streamlit_app import render_backtest_page


initialize_ui()
apply_daily_style()
render_backtest_page()
