from __future__ import annotations

import pandas as pd
import pytest

from src.factors import FactorBase, FactorRegistry, FactorSpec, default_registry


class DummyFactor(FactorBase):
    spec = FactorSpec(
        factor_id="dummy",
        name="Dummy",
        description="Test factor",
        category="test",
        default_params={"window": 3},
        param_schema={"window": {"type": "int"}},
    )

    def compute(self, prices: dict[str, pd.DataFrame], date: pd.Timestamp) -> pd.Series:
        return pd.Series({symbol: 1.0 for symbol in prices})


def test_factor_spec_contains_metadata() -> None:
    spec = DummyFactor.spec

    assert spec.factor_id == "dummy"
    assert spec.name == "Dummy"
    assert spec.category == "test"
    assert "window" in spec.param_schema


def test_factor_base_merges_default_params_and_hashes() -> None:
    factor = DummyFactor(window=5)

    assert factor.params["window"] == 5
    assert factor.params_hash == DummyFactor(window=5).params_hash
    assert factor.params_hash != DummyFactor(window=3).params_hash


def test_factor_registry_register_get_create_and_list() -> None:
    registry = FactorRegistry()
    registry.register(DummyFactor)

    assert registry.get("dummy") is DummyFactor
    assert isinstance(registry.create("dummy"), DummyFactor)
    assert registry.list_all()[0].factor_id == "dummy"
    assert list(registry.ids()) == ["dummy"]


def test_factor_registry_rejects_duplicate_ids() -> None:
    registry = FactorRegistry()
    registry.register(DummyFactor)

    with pytest.raises(ValueError):
        registry.register(DummyFactor)


def test_default_factor_registry_contains_builtin_factors() -> None:
    registry = default_registry()

    assert {"momentum", "volatility", "turnover", "mean_reversion"}.issubset(set(registry.ids()))
