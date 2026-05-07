from src.strategies.base import Signal, StrategyBase, StrategyDecision, StrategySpec
from src.strategies.buy_and_hold import BuyAndHoldStrategy
from src.strategies.monthly_momentum import MonthlyMomentumRotationStrategy
from src.strategies.multi_factor import MultiFactorStrategy
from src.strategies.registry import StrategyRegistry, auto_discover_strategies, default_registry
from src.strategies.research_strategies import (
    EqualWeightRebalanceStrategy,
    MovingAverageTrendStrategy,
    VolatilityAdjustedMomentumStrategy,
)

__all__ = [
    "BuyAndHoldStrategy",
    "EqualWeightRebalanceStrategy",
    "MonthlyMomentumRotationStrategy",
    "MovingAverageTrendStrategy",
    "MultiFactorStrategy",
    "Signal",
    "StrategyBase",
    "StrategyDecision",
    "StrategyRegistry",
    "StrategySpec",
    "VolatilityAdjustedMomentumStrategy",
    "auto_discover_strategies",
    "default_registry",
]
