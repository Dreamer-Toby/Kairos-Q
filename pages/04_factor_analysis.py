from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs
from src.visualization.streamlit_app import _default_page_context, _render_factor_analysis


st.set_page_config(page_title="Factor Analysis", layout="wide")
ensure_project_dirs()
ctx = _default_page_context()
_render_factor_analysis(
    default_symbols=ctx["symbols"],
    default_start_date=ctx["start_date"],
    default_end_date=ctx["end_date"],
    default_provider_id=ctx["data_provider_id"],
    default_adjust=ctx["adjust"],
)
