from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs
from src.visualization.streamlit_app import _render_run_history


st.set_page_config(page_title="Run History", layout="wide")
ensure_project_dirs()
_render_run_history()
