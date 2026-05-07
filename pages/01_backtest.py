from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs
from src.visualization.streamlit_app import render_backtest_page


st.set_page_config(page_title="Backtest", layout="wide")
ensure_project_dirs()
render_backtest_page()
