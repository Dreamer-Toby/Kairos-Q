from __future__ import annotations

from pathlib import Path

import pytest

from src.config_presets import delete_preset, list_presets, load_preset, save_preset, validate_preset


def _preset() -> dict:
    return {
        "strategy_id": "equal_weight_rebalance",
        "symbols": ["AAA", "BBB"],
        "start_date": "2024-01-01",
        "end_date": "2024-03-31",
        "initial_cash": 100000.0,
        "commission": 0.0003,
        "strategy_params": {"rebalance_frequency": "monthly"},
        "data_provider": "csv",
    }


def test_config_presets_save_load_list_and_delete(tmp_path: Path) -> None:
    save_preset("my preset", _preset(), tmp_path)

    assert "my_preset" in list_presets(tmp_path, include_builtin=False)
    loaded = load_preset("my_preset", tmp_path)
    assert loaded["strategy_id"] == "equal_weight_rebalance"
    assert delete_preset("my_preset", tmp_path) is True
    assert "my_preset" not in list_presets(tmp_path, include_builtin=False)


def test_config_preset_validation_reports_missing_fields() -> None:
    validation = validate_preset({"strategy_id": "x"})

    assert validation.valid is False
    assert "symbols" in validation.missing_fields


def test_config_preset_load_reports_broken_json(tmp_path: Path) -> None:
    (tmp_path / "broken.json").write_text("{bad-json", encoding="utf-8")

    with pytest.raises(ValueError, match="读取失败"):
        load_preset("broken", tmp_path)
