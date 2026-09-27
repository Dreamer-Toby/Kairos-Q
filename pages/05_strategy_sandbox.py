from __future__ import annotations

from src.visualization.daily_dashboard import initialize_ui, apply_daily_style
from src.visualization.streamlit_app import _default_page_context, _render_strategy_sandbox


initialize_ui()
apply_daily_style()
ctx = _default_page_context()
_render_strategy_sandbox(
    default_symbols=ctx["symbols"],
    default_start_date=ctx["start_date"],
    default_end_date=ctx["end_date"],
    initial_cash=ctx["initial_cash"],
    commission=ctx["commission"],
    data_provider_id=ctx["data_provider_id"],
    backtest_engine_id=ctx["backtest_engine_id"],
    adjust=ctx["adjust"],
    market_rule=ctx["market_rule"],
    cash_policy=ctx["cash_policy"],
    portfolio_constraints=ctx["portfolio_constraints"],
    benchmark_config=ctx["benchmark_config"],
)
