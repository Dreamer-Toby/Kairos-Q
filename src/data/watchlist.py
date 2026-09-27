from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from src.data.akshare_provider import AKShareETFProvider
from src.data.daily_cache import completed_daily_date


def sync_watchlist(provider: AKShareETFProvider | None = None, *,
                   symbols: list[str] | None = None, end: date | None = None,
                   progress: Callable[[float], None] | None = None) -> list[dict]:
    provider = provider or AKShareETFProvider()
    symbols = list(provider.daily_cache.watchlist()) if symbols is None else symbols
    end = min(end or completed_daily_date(), completed_daily_date())
    start = end - timedelta(days=364)
    results = []
    for index, symbol in enumerate(dict.fromkeys(symbols)):
        try:
            frame = provider.get_symbol_history(symbol, start, end)
            results.append({"标的": symbol, "状态": "已同步", "日线数": len(frame), "最新日期": str(frame.index[-1].date()), "说明": ""})
        except Exception as exc:
            results.append({"标的": symbol, "状态": "待重试", "日线数": 0, "最新日期": "—", "说明": str(exc)})
        if progress:
            progress((index + 1) / len(symbols))
    return results
