from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Mapping

import pandas as pd


@dataclass(frozen=True)
class Quote:
    symbol: str
    timestamp: datetime
    last_price: float
    open: float
    high: float
    low: float
    pre_close: float
    volume: float
    amount: float
    turnover: float | None = None
    bid_price: float | None = None
    ask_price: float | None = None
    bid_volume: float | None = None
    ask_volume: float | None = None
    change_pct: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timestamp": self.timestamp.isoformat(timespec="seconds"),
            "last_price": float(self.last_price),
            "open": float(self.open),
            "high": float(self.high),
            "low": float(self.low),
            "pre_close": float(self.pre_close),
            "volume": float(self.volume),
            "amount": float(self.amount),
            "turnover": _optional_float(self.turnover),
            "bid_price": _optional_float(self.bid_price),
            "ask_price": _optional_float(self.ask_price),
            "bid_volume": _optional_float(self.bid_volume),
            "ask_volume": _optional_float(self.ask_volume),
            "change_pct": _optional_float(self.change_pct),
        }

    @classmethod
    def from_mapping(cls, payload: Mapping[str, Any]) -> "Quote":
        timestamp = payload.get("timestamp")
        return cls(
            symbol=str(payload["symbol"]),
            timestamp=pd.Timestamp(timestamp or datetime.now()).to_pydatetime(),
            last_price=_float(payload.get("last_price")),
            open=_float(payload.get("open")),
            high=_float(payload.get("high")),
            low=_float(payload.get("low")),
            pre_close=_float(payload.get("pre_close")),
            volume=_float(payload.get("volume")),
            amount=_float(payload.get("amount")),
            turnover=_none_or_float(payload.get("turnover")),
            bid_price=_none_or_float(payload.get("bid_price")),
            ask_price=_none_or_float(payload.get("ask_price")),
            bid_volume=_none_or_float(payload.get("bid_volume")),
            ask_volume=_none_or_float(payload.get("ask_volume")),
            change_pct=_none_or_float(payload.get("change_pct")),
        )


@dataclass(frozen=True)
class QuoteSnapshot:
    timestamp: datetime
    quotes: dict[str, Quote] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(timespec="seconds"),
            "quotes": {symbol: quote.to_dict() for symbol, quote in self.quotes.items()},
        }

    def to_frame(self) -> pd.DataFrame:
        if not self.quotes:
            return pd.DataFrame()
        return pd.DataFrame([quote.to_dict() for quote in self.quotes.values()])


def _float(value: Any) -> float:
    try:
        return float(value)
    except Exception:
        return 0.0


def _none_or_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        parsed = float(value)
    except Exception:
        return None
    if pd.isna(parsed):
        return None
    return parsed


def _optional_float(value: float | None) -> float | None:
    return None if value is None else float(value)
