from __future__ import annotations

import numpy as np
import pandas as pd

from src.factors import MeanReversionFactor, MomentumFactor, TurnoverFactor, VolatilityFactor


def _frame(close: list[float], volume: list[float] | None = None, shares: list[float] | None = None) -> pd.DataFrame:
    volume = volume or [100.0 + index * 10 for index in range(len(close))]
    data: dict[str, list[float]] = {
        "open": close,
        "high": [value + 1 for value in close],
        "low": [value - 1 for value in close],
        "close": close,
        "volume": volume,
        "amount": [value * vol for value, vol in zip(close, volume)],
    }
    if shares is not None:
        data["free_float_shares"] = shares
    return pd.DataFrame(data, index=pd.date_range("2024-01-01", periods=len(close), freq="D"))


def test_momentum_factor_calculates_n_day_return() -> None:
    prices = {"AAA": _frame([10.0, 12.0, 15.0])}

    values = MomentumFactor(window=2).compute(prices, pd.Timestamp("2024-01-03"))

    assert round(float(values["AAA"]), 6) == 0.5


def test_volatility_factor_calculates_return_std() -> None:
    close = [10.0, 12.0, 11.0, 13.0]
    prices = {"AAA": _frame(close)}

    values = VolatilityFactor(window=2).compute(prices, pd.Timestamp("2024-01-04"))

    expected = pd.Series(close).pct_change().dropna().tail(2).std()
    assert round(float(values["AAA"]), 8) == round(float(expected), 8)


def test_turnover_factor_uses_free_float_shares_when_available() -> None:
    prices = {"AAA": _frame([10.0, 11.0], volume=[100.0, 200.0], shares=[1000.0, 1000.0])}

    values = TurnoverFactor(window=2).compute(prices, pd.Timestamp("2024-01-02"))

    assert round(float(values["AAA"]), 6) == 0.15


def test_turnover_factor_falls_back_to_volume_change() -> None:
    prices = {"AAA": _frame([10.0, 11.0, 12.0], volume=[100.0, 150.0, 300.0])}

    values = TurnoverFactor(window=2).compute(prices, pd.Timestamp("2024-01-03"))

    assert round(float(values["AAA"]), 6) == 0.75


def test_mean_reversion_factor_calculates_ma_deviation() -> None:
    prices = {"AAA": _frame([10.0, 12.0, 14.0])}

    values = MeanReversionFactor(window=3).compute(prices, pd.Timestamp("2024-01-03"))

    assert round(float(values["AAA"]), 6) == round(14.0 / 12.0 - 1.0, 6)


def test_builtin_factors_return_nan_when_data_is_insufficient() -> None:
    prices = {"AAA": _frame([10.0, 11.0])}

    values = MomentumFactor(window=5).compute(prices, pd.Timestamp("2024-01-02"))

    assert np.isnan(values["AAA"])


def test_builtin_factors_support_single_symbol_output() -> None:
    prices = {"AAA": _frame([10.0, 11.0, 12.0])}

    values = MeanReversionFactor(window=2).compute(prices, pd.Timestamp("2024-01-03"))

    assert values.index.tolist() == ["AAA"]
    assert pd.notna(values["AAA"])


def test_factor_compute_does_not_use_future_data() -> None:
    base = {"AAA": _frame([10.0, 12.0, 15.0])}
    with_future = {"AAA": _frame([10.0, 12.0, 15.0, 1000.0])}

    base_value = MomentumFactor(window=2).compute(base, pd.Timestamp("2024-01-03"))
    future_value = MomentumFactor(window=2).compute(with_future, pd.Timestamp("2024-01-03"))

    assert float(base_value["AAA"]) == float(future_value["AAA"])
