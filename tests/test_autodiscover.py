from __future__ import annotations

import textwrap

import pandas as pd

from src.data.signals import ExternalSignal, SignalStore
from src.factors.registry import FactorRegistry, auto_discover_factors, default_registry as default_factor_registry
from src.factors.sentiment import SentimentFactor
from src.strategies.news_aware import NewsAwareStrategy
from src.strategies.registry import StrategyRegistry, auto_discover_strategies, default_registry as default_strategy_registry


def test_default_factor_registry_includes_sentiment_factor() -> None:
    assert "external_sentiment" in set(default_factor_registry().ids())


def test_sentiment_factor_reads_signal_store(tmp_path) -> None:
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    store.write_signal(ExternalSignal("2024-01-02", "600000", "sentiment", 0.8, 0.5, "agent"))
    factor = SentimentFactor(db_path=tmp_path / "market.duckdb")

    values = factor.compute({"600000": pd.DataFrame(), "000001": pd.DataFrame()}, pd.Timestamp("2024-01-02"))

    assert float(values.loc["600000"]) == 0.4
    assert pd.isna(values.loc["000001"])


def test_news_aware_strategy_reads_signal_store(tmp_path) -> None:
    store = SignalStore(tmp_path / "market.duckdb", retention_days=9999)
    store.write_signals(
        [
            ExternalSignal("2024-01-02", "600000", "sentiment", 0.8, 1.0, "agent"),
            ExternalSignal("2024-01-02", "000001", "sentiment", 0.2, 1.0, "agent"),
        ]
    )
    strategy = NewsAwareStrategy()

    decision = strategy.generate_target_weights(
        {"600000": pd.DataFrame(index=[pd.Timestamp("2024-01-02")]), "000001": pd.DataFrame(index=[pd.Timestamp("2024-01-02")])},
        pd.Timestamp("2024-01-02"),
        ["600000", "000001"],
        {"db_path": tmp_path / "market.duckdb", "top_n": 1},
        {},
    )

    assert decision is not None
    assert decision.target_weights["600000"] == 1.0
    assert decision.target_weights["000001"] == 0.0


def test_strategy_auto_discovery_imports_custom_module(tmp_path, monkeypatch) -> None:
    module = tmp_path / "custom_strategy.py"
    module.write_text(
        textwrap.dedent(
            """
            import pandas as pd
            from src.strategies.base import StrategyBase, StrategySpec

            class CustomDiscoveredStrategy(StrategyBase):
                spec = StrategySpec(
                    strategy_id="custom_discovered",
                    name="Custom",
                    description="test",
                    default_params={},
                    param_schema={},
                    required_data_fields=["close"],
                    supported_frequencies=["daily"],
                    asset_types=["etf"],
                )
                def generate_target_weights(self, market_data, current_date, symbols, params, state):
                    return None
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    registry = auto_discover_strategies(StrategyRegistry(), package_dir=tmp_path)

    assert "custom_discovered" in set(registry.ids())


def test_factor_auto_discovery_imports_custom_module(tmp_path, monkeypatch) -> None:
    module = tmp_path / "custom_factor.py"
    module.write_text(
        textwrap.dedent(
            """
            import pandas as pd
            from src.factors.base import FactorBase, FactorSpec

            class CustomDiscoveredFactor(FactorBase):
                spec = FactorSpec(
                    factor_id="custom_factor",
                    name="Custom Factor",
                    description="test",
                    category="custom",
                    default_params={},
                    param_schema={},
                )
                def compute(self, prices, date):
                    return pd.Series(dtype="float64")
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    registry = auto_discover_factors(FactorRegistry(), package_dir=tmp_path)

    assert "custom_factor" in set(registry.ids())


def test_default_strategy_registry_includes_news_aware_strategy() -> None:
    assert "news_aware" in set(default_strategy_registry().ids())
