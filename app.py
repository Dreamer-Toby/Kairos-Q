from __future__ import annotations

import streamlit as st

from src.visualization.daily_dashboard import initialize_ui, render_daily_dashboard


def main() -> None:
    st.set_page_config(page_title="Kairos · 日线研究", page_icon=":material/monitoring:", layout="wide")
    initialize_ui()
    page = st.navigation({
        "日线研究": [
            st.Page(render_daily_dashboard, title="日线工作台", icon=":material/monitoring:", default=True),
            st.Page("pages/01_backtest.py", title="策略回测", icon=":material/trending_up:", url_path="backtest"),
            st.Page("pages/02_run_history.py", title="研究记录", icon=":material/history:", url_path="run_history"),
        ],
        "研究工具": [
            st.Page("pages/04_factor_analysis.py", title="因子分析", url_path="factor_analysis"),
            st.Page("pages/05_strategy_sandbox.py", title="策略沙箱", url_path="strategy_sandbox"),
            st.Page("pages/03_batch_experiments.py", title="批量实验", url_path="batch_experiments"),
            st.Page("pages/06_paper_trading.py", title="日终模拟交易", url_path="paper_trading"),
        ],
        "资料与设置": [
            st.Page("pages/07_data_management.py", title="数据管理", url_path="data_management"),
            st.Page("pages/08_system.py", title="系统管理", url_path="system"),
        ],
    })
    page.run()


if __name__ == "__main__":
    main()
