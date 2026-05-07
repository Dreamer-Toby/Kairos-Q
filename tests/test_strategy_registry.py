from __future__ import annotations

from src.strategies import default_registry


def test_registry_discovers_monthly_momentum_strategy() -> None:
    registry = default_registry()
    assert "monthly_momentum_rotation" in set(registry.ids())


def test_registry_discovers_buy_and_hold_strategy() -> None:
    registry = default_registry()
    assert "buy_and_hold" in set(registry.ids())

