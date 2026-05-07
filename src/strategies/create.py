from __future__ import annotations

import argparse
import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
STRATEGIES_DIR = PROJECT_ROOT / "src" / "strategies"
TESTS_DIR = PROJECT_ROOT / "tests"
REGISTRY_PATH = STRATEGIES_DIR / "registry.py"


def create_strategy_skeleton(name: str, *, project_root: Path | str = PROJECT_ROOT) -> dict[str, Path]:
    root = Path(project_root)
    strategy_id = _normalize_name(name)
    class_name = _class_name(strategy_id)
    strategy_path = root / "src" / "strategies" / f"{strategy_id}.py"
    test_path = root / "tests" / f"test_{strategy_id}.py"
    registry_path = root / "src" / "strategies" / "registry.py"

    if strategy_path.exists() or test_path.exists():
        raise FileExistsError(f"策略或测试文件已存在: {strategy_id}")

    strategy_path.write_text(_strategy_template(strategy_id, class_name), encoding="utf-8")
    test_path.write_text(_test_template(strategy_id, class_name), encoding="utf-8")
    _update_registry(registry_path, strategy_id, class_name)
    return {"strategy": strategy_path, "test": test_path, "registry": registry_path}


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a StrategyBase skeleton.")
    parser.add_argument("name", help="snake_case strategy id, e.g. my_new_strategy")
    args = parser.parse_args()
    paths = create_strategy_skeleton(args.name)
    for kind, path in paths.items():
        print(f"{kind}: {path}")


def _normalize_name(name: str) -> str:
    value = str(name).strip().lower().replace("-", "_")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", value):
        raise ValueError("策略名必须是 snake_case，并以英文字母开头。")
    return value


def _class_name(strategy_id: str) -> str:
    base = "".join(part.capitalize() for part in strategy_id.split("_"))
    return base if base.endswith("Strategy") else f"{base}Strategy"


def _update_registry(path: Path, strategy_id: str, class_name: str) -> None:
    text = path.read_text(encoding="utf-8")
    import_line = f"    from src.strategies.{strategy_id} import {class_name}\n"
    register_line = f"    registry.register({class_name})\n"
    if import_line in text or register_line in text:
        raise ValueError(f"策略已注册: {strategy_id}")

    return_marker = "    registry = StrategyRegistry()\n"
    if return_marker not in text:
        raise ValueError("无法定位 default_registry() 注册区域。")
    text = text.replace(return_marker, import_line + "\n" + return_marker, 1)

    final_marker = "    return registry\n"
    if final_marker not in text:
        raise ValueError("无法定位 default_registry() return。")
    text = text.replace(final_marker, register_line + final_marker, 1)
    path.write_text(text, encoding="utf-8")


def _strategy_template(strategy_id: str, class_name: str) -> str:
    return f'''from __future__ import annotations

from typing import Any, Mapping, Sequence

import pandas as pd

from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec


class {class_name}(StrategyBase):
    """TODO: Replace this docstring with the strategy idea and signal timing."""

    spec = StrategySpec(
        strategy_id="{strategy_id}",
        name="{class_name}",
        description="TODO: Describe the strategy in one sentence.",
        default_params={{"rebalance_frequency": "monthly"}},
        param_schema={{
            "rebalance_frequency": {{
                "type": "select",
                "label": "Rebalance frequency",
                "options": ["daily", "weekly", "monthly"],
                "default": "monthly",
            }},
        }},
        required_data_fields=["open", "high", "low", "close", "volume"],
        supported_frequencies=["daily"],
        asset_types=["etf", "stock"],
    )

    def generate_target_weights(
        self,
        market_data: Mapping[str, pd.DataFrame],
        current_date: pd.Timestamp,
        symbols: Sequence[str],
        params: Mapping[str, Any],
        state: dict[str, Any],
    ) -> StrategyDecision | None:
        # TODO: Use only data whose index <= current_date. Never read future bars.
        # TODO: Return None when no rebalance should happen.
        merged = self.merge_params(params)
        _ = merged
        selected_symbols = list(symbols)
        if not selected_symbols:
            return None
        weight = 1.0 / len(selected_symbols)
        target_weights = {{symbol: weight for symbol in selected_symbols}}
        signals = [
            Signal(symbol=symbol, score=None, selected=True, target_weight=target_weights[symbol])
            for symbol in selected_symbols
        ]
        return StrategyDecision(
            date=pd.Timestamp(current_date),
            target_weights=target_weights,
            signals=signals,
            reason="TODO: explain why this rebalance was generated",
        )
'''


def _test_template(strategy_id: str, class_name: str) -> str:
    return f'''from __future__ import annotations

import pandas as pd

from src.strategies import default_registry
from src.strategies.{strategy_id} import {class_name}


def _mock_data() -> dict[str, pd.DataFrame]:
    dates = pd.bdate_range("2024-01-01", periods=5)
    frame = pd.DataFrame(
        {{"open": 1.0, "high": 1.1, "low": 0.9, "close": 1.0, "volume": 1000}},
        index=dates,
    )
    return {{"AAA": frame.copy(), "BBB": frame.copy()}}


def test_{strategy_id}_is_registered() -> None:
    assert "{strategy_id}" in set(default_registry().ids())


def test_{strategy_id}_generates_basic_mock_decision() -> None:
    strategy = {class_name}()
    market_data = _mock_data()

    decision = strategy.generate_target_weights(
        market_data=market_data,
        current_date=pd.Timestamp("2024-01-05"),
        symbols=["AAA", "BBB"],
        params={{}},
        state={{}},
    )

    assert decision is not None
    assert abs(sum(decision.target_weights.values()) - 1.0) < 1e-9
'''


if __name__ == "__main__":
    main()
