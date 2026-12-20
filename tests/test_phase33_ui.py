from __future__ import annotations

from pathlib import Path


def test_data_manager_exposes_external_signal_area() -> None:
    source = Path("src/visualization/streamlit_app.py").read_text(encoding="utf-8")

    assert "外部信号" in source
    assert "FileSignalIngester" in source
    assert "_render_external_signal_manager" in source


def test_strategy_interface_document_exists() -> None:
    assert Path("docs/strategy_development_guide.md").exists()
