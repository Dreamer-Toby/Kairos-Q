from __future__ import annotations

from datetime import datetime

import pytest

from src.broker import TWAPAlgo, VWAPAlgo
from src.oms import Order


def test_twap_splits_order_evenly() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=100, price=4.0)
    algo = TWAPAlgo(slices=4, interval_minutes=10, start_time=datetime(2024, 1, 1, 9, 30))

    plans = algo.split(order)

    assert len(plans) == 4
    assert sum(plan.quantity for plan in plans) == 100
    assert plans[1].scheduled_time == "2024-01-01T09:40:00"


def test_twap_handles_remainder_quantity() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=101, price=4.0)

    quantities = [plan.quantity for plan in TWAPAlgo(slices=4, start_time=datetime(2024, 1, 1)).split(order)]

    assert quantities == [26, 25, 25, 25]


def test_twap_limits_slices_when_quantity_too_small() -> None:
    order = Order(symbol="510300", direction="BUY", quantity=2, price=4.0)

    plans = TWAPAlgo(slices=5, start_time=datetime(2024, 1, 1)).split(order)

    assert len(plans) == 2
    assert [plan.quantity for plan in plans] == [1, 1]


def test_twap_invalid_slices_raise() -> None:
    with pytest.raises(ValueError):
        TWAPAlgo(slices=0)


def test_vwap_placeholder_raises() -> None:
    with pytest.raises(NotImplementedError):
        VWAPAlgo().split(Order(symbol="510300", direction="BUY", quantity=100, price=4.0))
