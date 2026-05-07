from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs
from src.visualization.streamlit_app import _render_data_manager


st.set_page_config(page_title="Data Management", layout="wide")
ensure_project_dirs()
_render_data_manager()
