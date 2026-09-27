from __future__ import annotations

from src.visualization.daily_dashboard import initialize_ui, apply_daily_style
from src.visualization.streamlit_app import _default_page_context, _render_paper_trading


initialize_ui()
apply_daily_style()
ctx = _default_page_context()
_render_paper_trading(
    default_strategy_id=ctx["strategy_id"],
    default_symbols=ctx["symbols"],
    initial_cash=ctx["initial_cash"],
    commission=ctx["commission"],
    data_provider_id=ctx["data_provider_id"],
    adjust=ctx["adjust"],
    market_rule=ctx["market_rule"],
    portfolio_constraints=ctx["portfolio_constraints"],
)
