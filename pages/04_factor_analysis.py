from __future__ import annotations

from src.visualization.daily_dashboard import initialize_ui, apply_daily_style
from src.visualization.streamlit_app import _default_page_context, _render_factor_analysis


initialize_ui()
apply_daily_style()
ctx = _default_page_context()
_render_factor_analysis(
    default_symbols=ctx["symbols"],
    default_start_date=ctx["start_date"],
    default_end_date=ctx["end_date"],
    default_provider_id=ctx["data_provider_id"],
    default_adjust=ctx["adjust"],
)
