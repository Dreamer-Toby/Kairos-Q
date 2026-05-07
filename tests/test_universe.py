from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

from src.data.universe import (
    DynamicUniverseProvider,
    StaticUniverseProvider,
    UniverseProvider,
    build_survivorship_warnings,
    build_universe_provider,
    delete_universe_registry_record,
    load_universe_registry,
    save_universe_registry,
    upsert_universe_registry_record,
)
from src.engines import BacktestConfig, get_backtest_engine
from src.strategies import StrategyBase, StrategyDecision, StrategySpec
from src.strategies.base import Signal


def _market_frame(periods: int = 6, *, start: str = "2024-01-01", volume: float = 1_000.0) -> pd.DataFrame:
    dates = pd.date_range(start, periods=periods, freq="D")
    base = pd.Series(range(periods), index=dates, dtype=float) + 100.0
    frame = pd.DataFrame(
        {
            "open": base,
            "high": base + 1.0,
            "low": base - 1.0,
            "close": base,
            "volume": volume,
            "amount": base * volume,
        },
        index=dates,
    )
    frame.index.name = "date"
    return frame


def test_static_universe_returns_manual_symbols() -> None:
    provider = StaticUniverseProvider(["AAA", "BBB"])

    assert provider.get_tradable_symbols(date(2024, 1, 3)) == ["AAA", "BBB"]


def test_dynamic_universe_filters_exchange_and_listing_date() -> None:
    provider = DynamicUniverseProvider(
        records=[
            {"symbol": "AAA", "exchange": "SSE", "list_date": "2024-01-01", "average_volume": 1_000},
            {"symbol": "BBB", "exchange": "SZSE", "list_date": "2024-01-01", "average_volume": 1_000},
            {"symbol": "CCC", "exchange": "SSE", "list_date": "2024-02-01", "average_volume": 1_000},
        ],
        exchange="SSE",
        listed_before="2024-01-31",
    )

    symbols = provider.get_tradable_symbols("2024-01-15", symbols=["AAA", "BBB", "CCC"])

    assert symbols == ["AAA"]


def test_delisted_symbol_is_removed_after_delist_date() -> None:
    provider = UniverseProvider(
        records=[{"symbol": "AAA", "list_date": "2024-01-01", "delist_date": "2024-01-05"}],
        base_symbols=["AAA"],
    )

    assert provider.get_tradable_symbols("2024-01-05") == ["AAA"]
    assert provider.get_tradable_symbols("2024-01-06") == []


def test_mark_delisted_updates_provider_record() -> None:
    provider = UniverseProvider(base_symbols=["AAA"])

    provider.mark_delisted("AAA", "2024-01-05", notes="manual delist")

    record = provider.get_record("AAA")
    assert record.status == "delisted"
    assert record.delist_date == "2024-01-05"
    assert provider.get_tradable_symbols("2024-01-06") == []


def test_long_suspension_removes_symbol_from_tradable_pool() -> None:
    frame = _market_frame(periods=5)
    frame["volume"] = [1_000, 0, 0, 0, 0]
    frame["is_suspended"] = [False, True, True, True, True]
    provider = UniverseProvider(
        records=[{"symbol": "AAA", "max_suspension_days": 2}],
        base_symbols=["AAA"],
    )

    symbols = provider.get_tradable_symbols("2024-01-04", market_data={"AAA": frame})

    assert symbols == []


def test_min_average_volume_filter_uses_market_data() -> None:
    provider = DynamicUniverseProvider(
        records=[{"symbol": "AAA", "list_date": "2024-01-01"}],
        base_symbols=["AAA"],
        min_average_volume=2_000,
    )

    symbols = provider.get_tradable_symbols("2024-01-05", market_data={"AAA": _market_frame(volume=500)})

    assert symbols == []


def test_forced_sell_symbols_are_detected_before_delist_execution_date() -> None:
    frame = _market_frame(periods=4)
    provider = UniverseProvider(
        records=[{"symbol": "AAA", "list_date": "2024-01-01", "delist_date": "2024-01-04"}],
        base_symbols=["AAA"],
    )

    forced = provider.get_forced_sell_symbols("2024-01-03", market_data={"AAA": frame})

    assert forced == ["AAA"]


def test_build_universe_provider_manual_mode_is_backward_compatible() -> None:
    provider = build_universe_provider(universe_mode="manual", base_symbols=["AAA"], universe_config={})

    assert provider is None


def test_build_universe_provider_loads_registry_records(tmp_path: Path) -> None:
    registry_path = tmp_path / "universe_registry.json"
    save_universe_registry([{"symbol": "AAA", "delist_date": "2024-01-05"}], registry_path)

    provider = build_universe_provider(
        universe_mode="universe_provider",
        base_symbols=["AAA"],
        universe_config={},
        registry_path=registry_path,
    )

    assert provider is not None
    assert provider.get_record("AAA").delist_date == "2024-01-05"


def test_universe_registry_upsert_and_delete_use_json_file(tmp_path: Path) -> None:
    registry_path = tmp_path / "universe_registry.json"

    upsert_universe_registry_record({"symbol": "AAA", "exchange": "SSE"}, registry_path)
    upsert_universe_registry_record({"symbol": "AAA", "exchange": "SZSE", "delist_date": "2024-01-05"}, registry_path)
    deleted = delete_universe_registry_record("AAA", registry_path)

    assert deleted == 1
    assert load_universe_registry(registry_path).empty


def test_survivorship_warning_for_symbol_listed_after_start_date() -> None:
    provider = UniverseProvider(
        records=[{"symbol": "AAA", "list_date": "2024-02-01"}],
        base_symbols=["AAA"],
    )

    warnings = build_survivorship_warnings(["AAA"], "2024-01-01", "2024-03-01", provider)

    assert any("上市日期晚于" in warning for warning in warnings)


def test_survivorship_warning_for_symbol_delisted_during_backtest() -> None:
    provider = UniverseProvider(
        records=[{"symbol": "AAA", "list_date": "2024-01-01", "delist_date": "2024-02-01"}],
        base_symbols=["AAA"],
    )

    warnings = build_survivorship_warnings(["AAA"], "2024-01-01", "2024-03-01", provider)

    assert any("退市" in warning for warning in warnings)


class _RecordingEqualWeightStrategy(StrategyBase):
    spec = StrategySpec(
        strategy_id="recording_equal_weight",
        name="RecordingEqualWeight",
        description="Test strategy that records symbols supplied by the engine.",
        default_params={},
        param_schema={},
        required_data_fields=["open", "high", "low", "close", "volume"],
        supported_frequencies=["daily"],
        asset_types=["etf"],
    )

    def __init__(self) -> None:
        self.seen_symbols: list[list[str]] = []

    def generate_target_weights(
        self,
        market_data: Mapping[str, pd.DataFrame],
        current_date: pd.Timestamp,
        symbols: Sequence[str],
        params: Mapping[str, Any],
        state: dict[str, Any],
    ) -> StrategyDecision | None:
        self.seen_symbols.append(list(symbols))
        if state.get("done") or not symbols:
            return None
        weight = 1.0 / len(symbols)
        state["done"] = True
        return StrategyDecision(
            date=current_date,
            target_weights={symbol: weight for symbol in symbols},
            signals=[Signal(symbol=symbol, score=None, selected=True, target_weight=weight) for symbol in symbols],
            reason="recording_equal_weight",
        )


class _HalfWeightRecordingStrategy(_RecordingEqualWeightStrategy):
    def generate_target_weights(
        self,
        market_data: Mapping[str, pd.DataFrame],
        current_date: pd.Timestamp,
        symbols: Sequence[str],
        params: Mapping[str, Any],
        state: dict[str, Any],
    ) -> StrategyDecision | None:
        self.seen_symbols.append(list(symbols))
        if state.get("done") or not symbols:
            return None
        weight = 0.5 / len(symbols)
        state["done"] = True
        return StrategyDecision(
            date=current_date,
            target_weights={symbol: weight for symbol in symbols},
            signals=[Signal(symbol=symbol, score=None, selected=True, target_weight=weight) for symbol in symbols],
            reason="recording_half_weight",
        )


def test_backtrader_engine_filters_strategy_symbols_with_universe_provider() -> None:
    symbols = ["AAA", "BBB"]
    market_data = {symbol: _market_frame(periods=5) for symbol in symbols}
    provider = UniverseProvider(
        records=[
            {"symbol": "AAA", "list_date": "2024-01-01"},
            {"symbol": "BBB", "list_date": "2024-02-01"},
        ],
        base_symbols=symbols,
    )
    strategy = _RecordingEqualWeightStrategy()

    result = get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=strategy,
        config=BacktestConfig(
            symbols=symbols,
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 5),
            initial_cash=100_000.0,
            commission=0.0,
            strategy_params={},
            universe_provider=provider,
        ),
    )

    assert strategy.seen_symbols[0] == ["AAA"]
    first_rebalance = result.rebalances[result.rebalances["signal_date"] == "2024-01-01"].set_index("symbol")
    assert float(first_rebalance.loc["AAA", "target_weight"]) == 1.0
    assert float(first_rebalance.loc["BBB", "target_weight"]) == 0.0


def test_backtrader_engine_records_delist_forced_sell_order() -> None:
    market_data = {"AAA": _market_frame(periods=4)}
    provider = UniverseProvider(
        records=[{"symbol": "AAA", "list_date": "2024-01-01", "delist_date": "2024-01-04"}],
        base_symbols=["AAA"],
    )

    result = get_backtest_engine("backtrader").run(
        market_data=market_data,
        strategy=_HalfWeightRecordingStrategy(),
        config=BacktestConfig(
            symbols=["AAA"],
            start_date=date(2024, 1, 1),
            end_date=date(2024, 1, 4),
            initial_cash=200_000.0,
            commission=0.0,
            strategy_params={},
            universe_provider=provider,
        ),
    )

    reasons = result.orders.get("reason", pd.Series(dtype=str)).fillna("").astype(str).tolist()
    stages = result.orders.get("execution_stage", pd.Series(dtype=str)).fillna("").astype(str).tolist()
    assert "delist_forced_sell" in reasons
    assert "delist_forced_sell" in stages
