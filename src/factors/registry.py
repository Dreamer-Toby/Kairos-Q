from __future__ import annotations

import importlib
import inspect
from pathlib import Path
from typing import Iterable
import warnings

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
    from src.factors.sentiment import SentimentFactor

    registry = FactorRegistry()
    registry.register(MomentumFactor)
    registry.register(VolatilityFactor)
    registry.register(TurnoverFactor)
    registry.register(MeanReversionFactor)
    registry.register(PEFactor)
    registry.register(PBFactor)
    registry.register(MarketCapFactor)
    registry.register(SentimentFactor)
    auto_discover_factors(registry)
    return registry


def auto_discover_factors(registry: FactorRegistry | None = None, *, package_dir: Path | str | None = None) -> FactorRegistry:
    target = registry or FactorRegistry()
    default_dir = Path(__file__).resolve().parent
    directory = Path(package_dir) if package_dir is not None else default_dir
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_") or path.stem in {"base", "registry", "__init__"}:
            continue
        module_name = f"src.factors.{path.stem}" if directory == default_dir else path.stem
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001
            warnings.warn(f"因子自动发现导入失败: {module_name}: {exc}", RuntimeWarning, stacklevel=2)
            continue
        for _, factor_cls in inspect.getmembers(module, inspect.isclass):
            if factor_cls is FactorBase or not issubclass(factor_cls, FactorBase):
                continue
            if factor_cls.__module__ != module.__name__:
                continue
            try:
                target.register(factor_cls)
            except ValueError:
                continue
            except Exception as exc:  # noqa: BLE001
                warnings.warn(f"因子自动注册失败: {factor_cls}: {exc}", RuntimeWarning, stacklevel=2)
    return target
