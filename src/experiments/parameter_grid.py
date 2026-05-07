from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import json


COMMON_STRATEGY_PARAM_NAMES = {
    "lookback",
    "top_n",
    "short_window",
    "long_window",
    "volatility_window",
    "rebalance_frequency",
    "weighting",
    "weighting_method",
    "target_symbols",
}


@dataclass
class ParameterGridValidation:
    valid: bool
    errors: list[str] = field(default_factory=list)


def parse_parameter_grid(json_text: str) -> dict[str, list[Any]]:
    try:
        payload = json.loads(json_text or "{}")
    except json.JSONDecodeError as exc:
        raise ValueError(f"parameter_grid JSON 格式错误：{exc.msg}") from exc
    if not isinstance(payload, dict):
        raise ValueError("parameter_grid 必须是 JSON object。")
    validation = validate_parameter_grid(payload)
    if not validation.valid:
        raise ValueError("; ".join(validation.errors))
    return {str(key): list(value) for key, value in payload.items()}


def validate_parameter_grid(grid: Mapping[str, Any]) -> ParameterGridValidation:
    errors: list[str] = []
    for key, value in grid.items():
        if not str(key).strip():
            errors.append("parameter_grid 包含空 key。")
        if isinstance(value, str) or not isinstance(value, Sequence):
            errors.append(f"parameter_grid[{key}] 必须是 list。")
            continue
        if len(value) == 0:
            errors.append(f"parameter_grid[{key}] 不能为空。")
    return ParameterGridValidation(valid=not errors, errors=errors)


def expand_parameter_grid(parameter_grid: Mapping[str, Sequence[Any]]) -> list[dict[str, Any]]:
    validation = validate_parameter_grid(parameter_grid)
    if not validation.valid:
        raise ValueError("; ".join(validation.errors))
    if not parameter_grid:
        return [{}]

    combinations: list[dict[str, Any]] = [{}]
    for key in parameter_grid.keys():
        combinations = [
            {**existing, str(key): value}
            for existing in combinations
            for value in list(parameter_grid[key])
        ]
    return combinations


def apply_parameter_set(base_config: Mapping[str, Any], parameter_set: Mapping[str, Any]) -> dict[str, Any]:
    config = deepcopy(dict(base_config))
    for key, value in parameter_set.items():
        _set_config_value(config, str(key), value)
    return config


def parameter_grid_preview(parameter_grid: Mapping[str, Sequence[Any]]) -> dict[str, Any]:
    validation = validate_parameter_grid(parameter_grid)
    if not validation.valid:
        raise ValueError("; ".join(validation.errors))
    counts = {str(key): len(list(value)) for key, value in parameter_grid.items()}
    total = 1
    for count in counts.values():
        total *= count
    return {"parameter_counts": counts, "total_runs": total}


def _set_config_value(config: dict[str, Any], path: str, value: Any) -> None:
    if "." in path:
        parts = path.split(".")
        cursor = config
        for part in parts[:-1]:
            child = cursor.get(part)
            if not isinstance(child, dict):
                child = {}
                cursor[part] = child
            cursor = child
        cursor[parts[-1]] = value
        return

    strategy_params = config.setdefault("strategy_params", {})
    if path in COMMON_STRATEGY_PARAM_NAMES or path in strategy_params:
        strategy_params[path] = value
    else:
        config[path] = value
