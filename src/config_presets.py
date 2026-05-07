from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import json

from src.config import PRESETS_DIR


REQUIRED_PRESET_FIELDS = [
    "strategy_id",
    "symbols",
    "start_date",
    "end_date",
    "initial_cash",
    "commission",
    "strategy_params",
    "data_provider",
]


@dataclass
class PresetValidationResult:
    valid: bool
    missing_fields: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def builtin_presets() -> dict[str, dict[str, Any]]:
    return {
        "baseline_etf_momentum": {
            "strategy_id": "monthly_momentum_rotation",
            "symbols": ["510300", "510500", "159915", "513100", "518880", "511010"],
            "start_date": "2020-01-01",
            "end_date": "",
            "initial_cash": 1_000_000.0,
            "commission": 0.0003,
            "strategy_params": {"lookback": 60, "top_n": 2, "rebalance_frequency": "monthly", "weighting": "equal"},
            "market_rules": {"enable_market_constraints": False},
            "cash_policy": {"cash_buffer_pct": 0.01},
            "risk_constraints": {"enabled": False},
            "benchmark_config": {"enabled": True, "benchmark_type": "buy_and_hold_symbol", "symbol": "510300"},
            "data_provider": "akshare",
        },
        "realistic_constraints": {
            "strategy_id": "monthly_momentum_rotation",
            "symbols": ["510300", "510500", "159915", "513100", "518880", "511010"],
            "start_date": "2020-01-01",
            "end_date": "",
            "initial_cash": 1_000_000.0,
            "commission": 0.0003,
            "strategy_params": {"lookback": 60, "top_n": 2, "rebalance_frequency": "monthly", "weighting": "equal"},
            "market_rules": {"enable_market_constraints": True, "slippage_bps": 5, "max_volume_participation": 0.1},
            "cash_policy": {"cash_buffer_pct": 0.01},
            "risk_constraints": {"enabled": False},
            "benchmark_config": {"enabled": True, "benchmark_type": "buy_and_hold_symbol", "symbol": "510300"},
            "data_provider": "akshare",
        },
        "conservative_risk_control": {
            "strategy_id": "monthly_momentum_rotation",
            "symbols": ["510300", "510500", "159915", "513100", "518880", "511010"],
            "start_date": "2020-01-01",
            "end_date": "",
            "initial_cash": 1_000_000.0,
            "commission": 0.0003,
            "strategy_params": {"lookback": 60, "top_n": 2, "rebalance_frequency": "monthly", "weighting": "equal"},
            "market_rules": {"enable_market_constraints": True, "slippage_bps": 5},
            "cash_policy": {"cash_buffer_pct": 0.02},
            "risk_constraints": {"enabled": True, "max_position_weight": 0.5, "min_cash_weight": 0.02},
            "benchmark_config": {"enabled": True, "benchmark_type": "buy_and_hold_symbol", "symbol": "510300"},
            "data_provider": "akshare",
        },
        "equal_weight_baseline": {
            "strategy_id": "equal_weight_rebalance",
            "symbols": ["510300", "510500", "159915", "513100", "518880", "511010"],
            "start_date": "2020-01-01",
            "end_date": "",
            "initial_cash": 1_000_000.0,
            "commission": 0.0003,
            "strategy_params": {"rebalance_frequency": "monthly", "target_symbols": ""},
            "market_rules": {"enable_market_constraints": False},
            "cash_policy": {"cash_buffer_pct": 0.01},
            "risk_constraints": {"enabled": False},
            "benchmark_config": {"enabled": True, "benchmark_type": "equal_weight_universe"},
            "data_provider": "akshare",
        },
    }


def list_presets(base_dir: Path | str = PRESETS_DIR, *, include_builtin: bool = True) -> list[str]:
    names: set[str] = set(builtin_presets() if include_builtin else {})
    directory = Path(base_dir)
    if directory.exists():
        names.update(path.stem for path in directory.glob("*.json") if path.is_file())
    return sorted(names)


def load_preset(name: str, base_dir: Path | str = PRESETS_DIR) -> dict[str, Any]:
    safe_name = _safe_name(name)
    path = Path(base_dir) / f"{safe_name}.json"
    if path.exists():
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"preset JSON 读取失败: {safe_name}: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"preset 必须是 JSON object: {safe_name}")
        return payload
    builtins = builtin_presets()
    if safe_name in builtins:
        return dict(builtins[safe_name])
    raise FileNotFoundError(f"preset 不存在: {safe_name}")


def save_preset(name: str, config: Mapping[str, Any], base_dir: Path | str = PRESETS_DIR) -> Path:
    safe_name = _safe_name(name)
    validation = validate_preset(config)
    if not validation.valid:
        raise ValueError(f"preset 缺少字段: {', '.join(validation.missing_fields)}")
    directory = Path(base_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{safe_name}.json"
    path.write_text(json.dumps(dict(config), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def delete_preset(name: str, base_dir: Path | str = PRESETS_DIR) -> bool:
    path = Path(base_dir) / f"{_safe_name(name)}.json"
    if not path.exists():
        return False
    path.unlink()
    return True


def validate_preset(config: Mapping[str, Any]) -> PresetValidationResult:
    missing = [field for field in REQUIRED_PRESET_FIELDS if field not in config]
    warnings: list[str] = []
    if "symbols" in config and not isinstance(config["symbols"], list):
        warnings.append("symbols_should_be_list")
    if "strategy_params" in config and not isinstance(config["strategy_params"], Mapping):
        warnings.append("strategy_params_should_be_object")
    return PresetValidationResult(valid=not missing, missing_fields=missing, warnings=warnings)


def _safe_name(name: str) -> str:
    safe = "".join(char if char.isalnum() or char in {"_", "-"} else "_" for char in str(name).strip())
    if not safe:
        raise ValueError("preset name 不能为空。")
    return safe
