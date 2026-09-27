from __future__ import annotations

from src.visualization.daily_dashboard import initialize_ui, apply_daily_style
from src.visualization.streamlit_app import _default_base_config, _render_batch_experiments


initialize_ui()
apply_daily_style()
_render_batch_experiments(_default_base_config())
