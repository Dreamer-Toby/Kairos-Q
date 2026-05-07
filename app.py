from __future__ import annotations

import streamlit as st

from src.config import ensure_project_dirs


PAGE_GUIDE = [
    ("Backtest / 回测", "选择策略、数据源、交易约束和风险约束，运行日频回测。"),
    ("Run History / 历史结果", "浏览历史 run、对比配置和绩效指标，打开 Run Report。"),
    ("Batch Experiments / 批量实验", "批量展开参数组合，生成实验汇总和敏感性分析。"),
    ("Factor Analysis / 因子分析", "计算因子面板、IC、分层收益、衰减和中性化暴露。"),
    ("Strategy Sandbox / 策略沙箱", "组合多个因子和优化器，快速验证多因子策略。"),
    ("Paper Trading / 模拟交易", "创建日终模拟交易 session，查看订单、持仓和复盘结果。"),
    ("Data Management / 数据管理", "管理行情、CSV、交易日历、行业数据、外部信号和标的池。"),
    ("System / 系统管理", "查看日志、调度、健康检查、Kill Switch、备份和运维状态。"),
]


def main() -> None:
    st.set_page_config(page_title="Kairos-Q", layout="wide")
    ensure_project_dirs()
    st.title("Kairos-Q")
    st.caption("本地量化研究、回测、模拟交易和运维控制台")
    st.info("请从左侧页面导航进入具体功能。回测页在 **Backtest / 回测**，当前页只作为应用入口。")

    cols = st.columns(2)
    for index, (name, description) in enumerate(PAGE_GUIDE):
        with cols[index % 2]:
            st.markdown(f"**{name}**")
            st.write(description)


if __name__ == "__main__":
    main()
