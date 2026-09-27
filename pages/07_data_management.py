from __future__ import annotations

from src.visualization.daily_dashboard import initialize_ui, apply_daily_style
from src.visualization.streamlit_app import _render_data_manager


initialize_ui()
apply_daily_style()
_render_data_manager()
