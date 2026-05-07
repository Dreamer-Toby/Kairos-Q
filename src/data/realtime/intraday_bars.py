from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from src.data.realtime.quote import Quote


SUPPORTED_INTERVALS = {"1min": 1, "5min": 5, "15min": 15}


@dataclass(frozen=True)
class IntradayBar:
    symbol: str
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    bar_interval: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timestamp": self.timestamp,
            "open": float(self.open),
            "high": float(self.high),
            "low": float(self.low),
            "close": float(self.close),
            "volume": float(self.volume),
            "amount": float(self.amount),
            "bar_interval": self.bar_interval,
        }


class IntradayBarBuilder:
    """Aggregate quote snapshots into minute bars."""

    def __init__(self, *, intervals: list[str] | None = None) -> None:
        self.intervals = intervals or ["1min"]
        invalid = [item for item in self.intervals if item not in SUPPORTED_INTERVALS]
        if invalid:
            raise ValueError(f"Unsupported intraday intervals: {invalid}")
        self._quotes: list[Quote] = []

    def add_quote(self, quote: Quote) -> list[IntradayBar]:
        self._quotes.append(quote)
        return self.build_bars()

    def add_quotes(self, quotes: list[Quote]) -> list[IntradayBar]:
        self._quotes.extend(quotes)
        return self.build_bars()

    def build_bars(self) -> list[IntradayBar]:
        if not self._quotes:
            return []
        rows = [quote.to_dict() for quote in self._quotes]
        frame = pd.DataFrame(rows)
        if frame.empty:
            return []
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
        frame = frame.dropna(subset=["timestamp", "symbol"]).sort_values(["symbol", "timestamp"])
        bars: list[IntradayBar] = []
        for interval in self.intervals:
            bucket = _bucket_frame(frame, interval)
            for row in bucket.itertuples(index=False):
                bars.append(
                    IntradayBar(
                        symbol=str(row.symbol),
                        timestamp=pd.Timestamp(row.timestamp).to_pydatetime(),
                        open=float(row.open),
                        high=float(row.high),
                        low=float(row.low),
                        close=float(row.close),
                        volume=float(row.volume),
                        amount=float(row.amount),
                        bar_interval=interval,
                    )
                )
        return bars

    def to_frame(self) -> pd.DataFrame:
        bars = self.build_bars()
        if not bars:
            return pd.DataFrame(columns=["symbol", "timestamp", "open", "high", "low", "close", "volume", "amount", "bar_interval"])
        return pd.DataFrame([bar.to_dict() for bar in bars])


def _bucket_frame(frame: pd.DataFrame, interval: str) -> pd.DataFrame:
    minutes = SUPPORTED_INTERVALS[interval]
    data = frame.copy()
    data["timestamp"] = data["timestamp"].dt.floor(f"{minutes}min")
    grouped = data.groupby(["symbol", "timestamp"], sort=True)
    return grouped.agg(
        open=("last_price", "first"),
        high=("last_price", "max"),
        low=("last_price", "min"),
        close=("last_price", "last"),
        volume=("volume", "max"),
        amount=("amount", "max"),
    ).reset_index()
