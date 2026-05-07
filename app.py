from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs
from src.visualization.streamlit_app import render_backtest_page


def main() -> None:
    st.set_page_config(page_title="Kairos-Q", layout="wide")
    ensure_project_dirs()
    st.session_state.setdefault("app_shell", "multipage")
    render_backtest_page()


if __name__ == "__main__":
    main()
