from __future__ import annotations

from datetime import date
from typing import Callable

from src.data.global_provider import GlobalDailyProvider
from src.data.bar_intervals import history_start
from src.market.instruments import completed_market_date


def sync_watchlist(provider: GlobalDailyProvider | None = None, *,
                   symbols: list[str] | None = None, end: date | None = None,
                   progress: Callable[[float], None] | None = None) -> list[dict]:
    provider = provider or GlobalDailyProvider()
    symbols = list(provider.daily_cache.watchlist()) if symbols is None else symbols
    results = []
    for index, symbol in enumerate(dict.fromkeys(symbols)):
        try:
            symbol_end = min(end, completed_market_date(symbol)) if end else completed_market_date(symbol)
            start = history_start(symbol_end)
            frame = provider.get_symbol_history(symbol, start, symbol_end)
            results.append({"标的": symbol, "状态": "已同步", "日线数": len(frame), "最新日期": str(frame.index[-1].date()), "说明": ""})
        except Exception as exc:
            results.append({"标的": symbol, "状态": "待重试", "日线数": 0, "最新日期": "—", "说明": str(exc)})
        if progress:
            progress((index + 1) / len(symbols))
    return results
