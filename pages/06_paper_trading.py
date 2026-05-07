from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs
from src.visualization.streamlit_app import _default_page_context, _render_paper_trading


st.set_page_config(page_title="Paper Trading", layout="wide")
ensure_project_dirs()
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
