from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from src.data.realtime import AKShareRealtimeProvider, Quote


def _spot_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {"代码": "510300", "最新价": 4.2, "今开": 4.1, "最高": 4.3, "最低": 4.0, "昨收": 4.0, "成交量": 1000, "成交额": 4200, "换手率": 1.2, "涨跌幅": 5.0},
            {"代码": "600000", "最新价": 10.0, "今开": 9.8, "最高": 10.1, "最低": 9.7, "昨收": 9.9, "成交量": 2000, "成交额": 20000, "换手率": 0.4, "涨跌幅": 1.0},
        ]
    )


def test_quote_model_round_trip() -> None:
    quote = Quote(
        symbol="510300",
        timestamp=datetime(2024, 1, 2, 10, 0),
        last_price=4.2,
        open=4.1,
        high=4.3,
        low=4.0,
        pre_close=4.0,
        volume=1000,
        amount=4200,
        change_pct=5.0,
    )

    restored = Quote.from_mapping(quote.to_dict())

    assert restored.symbol == "510300"
    assert restored.last_price == 4.2
    assert restored.change_pct == 5.0


def test_provider_subscribe_unsubscribe() -> None:
    provider = AKShareRealtimeProvider(fetch_fn=_spot_frame, clock=lambda: datetime(2024, 1, 2, 10, 0))

    provider.subscribe(["510300", "600000"])
    provider.unsubscribe(["600000"])
    provider.poll_once(force=True)

    assert provider.get_snapshot("510300") is not None
    assert provider.get_snapshot("600000") is None


def test_provider_poll_once_updates_snapshots() -> None:
    provider = AKShareRealtimeProvider(fetch_fn=_spot_frame, clock=lambda: datetime(2024, 1, 2, 10, 0))
    provider.subscribe(["510300"])

    quotes = provider.poll_once(force=True)

    assert list(quotes) == ["510300"]
    assert provider.get_snapshot("510300").last_price == 4.2


def test_provider_quote_callbacks_are_called() -> None:
    provider = AKShareRealtimeProvider(fetch_fn=_spot_frame, clock=lambda: datetime(2024, 1, 2, 10, 0))
    provider.subscribe(["510300"])
    received: list[str] = []
    provider.on_quote(lambda quote: received.append(quote.symbol))

    provider.poll_once(force=True)

    assert received == ["510300"]


def test_provider_trading_time_check() -> None:
    provider = AKShareRealtimeProvider(fetch_fn=_spot_frame)

    assert provider.is_trading_time(datetime(2024, 1, 2, 9, 30))
    assert not provider.is_trading_time(datetime(2024, 1, 2, 12, 0))


def test_provider_trading_time_uses_calendar_day_check() -> None:
    provider = AKShareRealtimeProvider(fetch_fn=_spot_frame)

    assert not provider.is_trading_time(datetime(2024, 1, 6, 10, 0))


def test_provider_error_degrades_to_warning() -> None:
    def _broken() -> pd.DataFrame:
        raise RuntimeError("network down")

    provider = AKShareRealtimeProvider(fetch_fn=_broken, clock=lambda: datetime(2024, 1, 2, 10, 0))
    provider.subscribe(["510300"])

    with pytest.warns(RuntimeWarning):
        quotes = provider.poll_once(force=True)

    assert quotes == {}
    assert provider.get_all_snapshots() == {}
