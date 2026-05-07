from __future__ import annotations

from pathlib import Path


def test_streamlit_factor_analysis_exposes_neutralization_selector() -> None:
    source = Path("src/visualization/streamlit_app.py").read_text(encoding="utf-8")

    assert "因子中性化" in source
    assert "industry_exposure_analysis" in source


def test_streamlit_data_manager_exposes_industry_refresh() -> None:
    source = Path("src/visualization/streamlit_app.py").read_text(encoding="utf-8")

    assert "_render_industry_data_manager" in source
    assert "更新行业分类缓存" in source
