from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs
from src.visualization.streamlit_app import _default_base_config, _render_batch_experiments


st.set_page_config(page_title="Batch Experiments", layout="wide")
ensure_project_dirs()
_render_batch_experiments(_default_base_config())
