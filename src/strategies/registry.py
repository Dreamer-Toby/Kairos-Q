from __future__ import annotations

from typing import Iterable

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
    return registry
