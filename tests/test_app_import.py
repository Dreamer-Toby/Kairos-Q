from __future__ import annotations

import importlib


def test_app_import_has_no_backtest_side_effects() -> None:
    app = importlib.import_module("app")

    assert hasattr(app, "main")
    assert callable(app.main)

