from __future__ import annotations

from pathlib import Path

import json

from src.analysis import diff_run_configs
from tests.run_fake_helpers import write_fake_run


def test_config_diff_detects_changed_added_removed_and_nested_paths(tmp_path: Path) -> None:
    run_a = write_fake_run(
        tmp_path,
        "20240101_120000_a",
        config_extra={
            "strategy_params": {"lookback": 60, "top_n": 1},
            "market_rule": {"lot_size": 100},
            "removed_key": "gone",
        },
    )
    run_b = write_fake_run(
        tmp_path,
        "20240102_120000_b",
        config_extra={
            "strategy_params": {"lookback": 120, "top_n": 1},
            "market_rule": {"lot_size": 100},
            "added_key": "new",
        },
    )

    diff = diff_run_configs(tmp_path, run_a.name, run_b.name)

    by_path = {row["path"]: row for _, row in diff.iterrows()}
    assert by_path["strategy_params.lookback"]["change_type"] == "changed"
    assert by_path["added_key"]["change_type"] == "added"
    assert by_path["removed_key"]["change_type"] == "removed"
    assert "market_rule.lot_size" not in by_path


def test_config_diff_serializes_list_and_dict_values_safely(tmp_path: Path) -> None:
    run_a = write_fake_run(tmp_path, "20240101_120000_a", config_extra={"symbols": ["AAA", "BBB"]})
    run_b = write_fake_run(tmp_path, "20240102_120000_b", config_extra={"symbols": ["AAA", "CCC"]})

    diff = diff_run_configs(tmp_path, run_a.name, run_b.name)

    row = diff[diff["path"] == "symbols"].iloc[0]
    assert "[\"AAA\", \"BBB\"]" in row["run_a_value"]
    assert "[\"AAA\", \"CCC\"]" in row["run_b_value"]
    assert "path" in diff.to_csv(index=False)


def test_config_diff_missing_config_raises_clear_error(tmp_path: Path) -> None:
    write_fake_run(tmp_path, "20240101_120000_a")
    missing = tmp_path / "20240102_120000_missing"
    missing.mkdir()

    try:
        diff_run_configs(tmp_path, "20240101_120000_a", missing.name)
    except FileNotFoundError as exc:
        assert "config.json" in str(exc)
    else:
        raise AssertionError("expected FileNotFoundError")
