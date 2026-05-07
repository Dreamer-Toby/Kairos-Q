from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import Sequence

import pandas as pd


class DataProvider(ABC):
    """Market data provider interface.

    Implementations may use AKShare, CSV, Tushare, databases or broker APIs.
    They must return standardized OHLCV frames and keep strategy concerns out.
    """

    @abstractmethod
    def get_history(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
        *,
        adjust: str = "qfq",
        use_cache: bool = True,
    ) -> dict[str, pd.DataFrame]:
        """Return symbol -> OHLCV frame indexed by DatetimeIndex."""

