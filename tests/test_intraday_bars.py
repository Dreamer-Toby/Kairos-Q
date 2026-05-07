from __future__ import annotations

from datetime import datetime

import pandas as pd

from src.data.db import MarketDB
from src.data.realtime import IntradayBarBuilder, Quote


def _quote(symbol: str, ts: str, price: float, volume: float = 100, amount: float = 1000) -> Quote:
    return Quote(
        symbol=symbol,
        timestamp=pd.Timestamp(ts).to_pydatetime(),
        last_price=price,
        open=price,
        high=price,
        low=price,
        pre_close=price,
        volume=volume,
        amount=amount,
    )


def test_intraday_builder_aggregates_one_minute_ohlc() -> None:
    builder = IntradayBarBuilder(intervals=["1min"])
    builder.add_quotes(
        [
            _quote("510300", "2024-01-02 09:30:01", 4.0, 100),
            _quote("510300", "2024-01-02 09:30:20", 4.3, 120),
            _quote("510300", "2024-01-02 09:30:50", 4.1, 150),
        ]
    )

    bars = builder.build_bars()

    assert len(bars) == 1
    assert bars[0].open == 4.0
    assert bars[0].high == 4.3
    assert bars[0].low == 4.0
    assert bars[0].close == 4.1
    assert bars[0].volume == 150


def test_intraday_builder_aggregates_five_minute_bucket() -> None:
    builder = IntradayBarBuilder(intervals=["5min"])
    builder.add_quotes(
        [
            _quote("510300", "2024-01-02 09:31:00", 4.0),
            _quote("510300", "2024-01-02 09:34:59", 4.2),
            _quote("510300", "2024-01-02 09:35:00", 4.4),
        ]
    )

    bars = builder.build_bars()

    assert len(bars) == 2
    assert bars[0].timestamp == datetime(2024, 1, 2, 9, 30)
    assert bars[1].timestamp == datetime(2024, 1, 2, 9, 35)


def test_intraday_builder_aggregates_fifteen_minute_bucket() -> None:
    builder = IntradayBarBuilder(intervals=["15min"])
    builder.add_quotes([_quote("510300", "2024-01-02 09:44:00", 4.0), _quote("510300", "2024-01-02 09:45:00", 4.2)])

    bars = builder.build_bars()

    assert [bar.timestamp for bar in bars] == [datetime(2024, 1, 2, 9, 30), datetime(2024, 1, 2, 9, 45)]


def test_intraday_builder_empty_frame() -> None:
    builder = IntradayBarBuilder(intervals=["1min"])

    assert builder.build_bars() == []
    assert builder.to_frame().empty


def test_market_db_stores_and_loads_intraday_bars(tmp_path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    frame = IntradayBarBuilder(intervals=["1min"]).add_quotes([_quote("510300", "2024-01-02 09:30:01", 4.0)])
    count = db.upsert_intraday_bars(pd.DataFrame([bar.to_dict() for bar in frame]))

    loaded = db.load_intraday_bars("510300", start="2024-01-02", end="2024-01-03", bar_interval="1min")

    assert count == 1
    assert len(loaded) == 1
    assert loaded.iloc[0]["close"] == 4.0


def test_market_db_cleans_old_intraday_bars(tmp_path) -> None:
    db = MarketDB(tmp_path / "market.duckdb")
    bars = pd.DataFrame(
        [
            {"symbol": "510300", "timestamp": datetime(2024, 1, 1, 9, 30), "open": 4, "high": 4, "low": 4, "close": 4, "volume": 1, "amount": 4, "bar_interval": "1min"},
            {"symbol": "510300", "timestamp": datetime(2024, 2, 1, 9, 30), "open": 5, "high": 5, "low": 5, "close": 5, "volume": 1, "amount": 5, "bar_interval": "1min"},
        ]
    )
    db.upsert_intraday_bars(bars)

    removed = db.delete_old_intraday_bars(retention_days=30, now=datetime(2024, 2, 15))

    assert removed == 1
    assert len(db.load_intraday_bars("510300", bar_interval="1min")) == 1
