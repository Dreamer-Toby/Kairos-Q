from __future__ import annotations

import importlib
import inspect
from pathlib import Path
from typing import Iterable
import warnings

from src.strategies.base import StrategyBase, StrategySpec


class StrategyRegistry:
    """Registry used by UI and engines to discover strategy plugins."""

    def __init__(self) -> None:
        self._strategies: dict[str, type[StrategyBase]] = {}

    def register(self, strategy_cls: type[StrategyBase]) -> None:
        spec = strategy_cls.spec
        if spec.strategy_id in self._strategies:
            raise ValueError(f"策略已注册: {spec.strategy_id}")
        self._strategies[spec.strategy_id] = strategy_cls

    def get(self, strategy_id: str) -> type[StrategyBase]:
        try:
            return self._strategies[strategy_id]
        except KeyError as exc:
            raise KeyError(f"未知策略: {strategy_id}") from exc

    def create(self, strategy_id: str) -> StrategyBase:
        return self.get(strategy_id)()

    def specs(self) -> list[StrategySpec]:
        return [strategy_cls.spec for strategy_cls in self._strategies.values()]

    def ids(self) -> Iterable[str]:
        return self._strategies.keys()


def default_registry() -> StrategyRegistry:
    from src.strategies.buy_and_hold import BuyAndHoldStrategy
    from src.strategies.monthly_momentum import MonthlyMomentumRotationStrategy
    from src.strategies.multi_factor import MultiFactorStrategy
    from src.strategies.research_strategies import (
        EqualWeightRebalanceStrategy,
        MovingAverageTrendStrategy,
        VolatilityAdjustedMomentumStrategy,
    )

    registry = StrategyRegistry()
    registry.register(MonthlyMomentumRotationStrategy)
    registry.register(BuyAndHoldStrategy)
    registry.register(EqualWeightRebalanceStrategy)
    registry.register(MovingAverageTrendStrategy)
    registry.register(VolatilityAdjustedMomentumStrategy)
    registry.register(MultiFactorStrategy)
    auto_discover_strategies(registry)
    return registry


def auto_discover_strategies(registry: StrategyRegistry | None = None, *, package_dir: Path | str | None = None) -> StrategyRegistry:
    target = registry or StrategyRegistry()
    default_dir = Path(__file__).resolve().parent
    directory = Path(package_dir) if package_dir is not None else default_dir
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_") or path.stem in {"base", "registry", "__init__"}:
            continue
        module_name = f"src.strategies.{path.stem}" if directory == default_dir else path.stem
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001
            warnings.warn(f"策略自动发现导入失败: {module_name}: {exc}", RuntimeWarning, stacklevel=2)
            continue
        for _, strategy_cls in inspect.getmembers(module, inspect.isclass):
            if strategy_cls is StrategyBase or not issubclass(strategy_cls, StrategyBase):
                continue
            if strategy_cls.__module__ != module.__name__:
                continue
            try:
                target.register(strategy_cls)
            except ValueError:
                continue
            except Exception as exc:  # noqa: BLE001
                warnings.warn(f"策略自动注册失败: {strategy_cls}: {exc}", RuntimeWarning, stacklevel=2)
    return target
