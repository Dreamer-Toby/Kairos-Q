from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import Sequence

import pandas as pd


class AltDataProvider(ABC):
    """Interface reserved for future alternative data sources."""

    provider_id = "alt_data"

    @abstractmethod
    def get_data(
        self,
        symbols: Sequence[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        """Return standardized alternative data rows for the requested symbols."""
