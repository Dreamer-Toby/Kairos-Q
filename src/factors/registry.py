from __future__ import annotations

from typing import Iterable

from src.factors.base import FactorBase, FactorSpec


class FactorRegistry:
    """Registry used by UI and analysis tools to discover factor plugins."""

    def __init__(self) -> None:
        self._factors: dict[str, type[FactorBase]] = {}

    def register(self, factor_cls: type[FactorBase]) -> None:
        spec = factor_cls.spec
        if spec.factor_id in self._factors:
            raise ValueError(f"因子已注册: {spec.factor_id}")
        self._factors[spec.factor_id] = factor_cls

    def get(self, factor_id: str) -> type[FactorBase]:
        try:
            return self._factors[factor_id]
        except KeyError as exc:
            raise KeyError(f"未知因子: {factor_id}") from exc

    def create(self, factor_id: str, **params: object) -> FactorBase:
        return self.get(factor_id)(**params)

    def specs(self) -> list[FactorSpec]:
        return [factor_cls.spec for factor_cls in self._factors.values()]

    def list_all(self) -> list[FactorSpec]:
        return self.specs()

    def ids(self) -> Iterable[str]:
        return self._factors.keys()


def default_registry() -> FactorRegistry:
    from src.factors.builtin import MomentumFactor, VolatilityFactor, TurnoverFactor, MeanReversionFactor
    from src.factors.fundamental import PEFactor, PBFactor, MarketCapFactor

    registry = FactorRegistry()
    registry.register(MomentumFactor)
    registry.register(VolatilityFactor)
    registry.register(TurnoverFactor)
    registry.register(MeanReversionFactor)
    registry.register(PEFactor)
    registry.register(PBFactor)
    registry.register(MarketCapFactor)
    return registry
