from __future__ import annotations

from pathlib import Path
from typing import Any

import json

import pandas as pd


CONFIG_DIFF_COLUMNS = ["path", "run_a_value", "run_b_value", "change_type"]


def diff_run_configs(base_dir: Path | str, run_a_id: str, run_b_id: str) -> pd.DataFrame:
    base_dir = Path(base_dir)
    config_a = load_run_config(base_dir / run_a_id)
    config_b = load_run_config(base_dir / run_b_id)
    return diff_configs(config_a, config_b)


def load_run_config(run_dir: Path | str) -> dict[str, Any]:
    path = Path(run_dir) / "config.json"
    if not path.exists():
        raise FileNotFoundError(f"缺少 config.json: {path}")
    with path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"config.json 不是对象: {path}")
    return payload


def diff_configs(config_a: dict[str, Any], config_b: dict[str, Any]) -> pd.DataFrame:
    rows: list[dict[str, str]] = []
    _diff_node("", config_a, config_b, rows)
    return pd.DataFrame(rows, columns=CONFIG_DIFF_COLUMNS)


def _diff_node(path: str, value_a: Any, value_b: Any, rows: list[dict[str, str]]) -> None:
    if isinstance(value_a, dict) and isinstance(value_b, dict):
        keys = sorted(set(value_a) | set(value_b))
        for key in keys:
            child_path = f"{path}.{key}" if path else str(key)
            has_a = key in value_a
            has_b = key in value_b
            if has_a and has_b:
                _diff_node(child_path, value_a[key], value_b[key], rows)
            elif has_a:
                rows.append(_row(child_path, value_a[key], None, "removed"))
            else:
                rows.append(_row(child_path, None, value_b[key], "added"))
        return

    if _normalized(value_a) != _normalized(value_b):
        rows.append(_row(path, value_a, value_b, "changed"))


def _row(path: str, value_a: Any, value_b: Any, change_type: str) -> dict[str, str]:
    return {
        "path": path,
        "run_a_value": _serialize_value(value_a),
        "run_b_value": _serialize_value(value_b),
        "change_type": change_type,
    }


def _normalized(value: Any) -> str:
    return _serialize_value(value)


def _serialize_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)
