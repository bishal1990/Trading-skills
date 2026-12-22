"""Market data provider interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime

import pandas as pd

BAR_MINUTES = 5
COLUMNS = ["open", "high", "low", "close", "volume"]


class MarketDataProvider(ABC):
    @abstractmethod
    def get_daily(self, symbols: list[str], start: date, end: date) -> dict[str, pd.DataFrame]:
        """Split-adjusted daily bars, both dates included, indexed by timezone-free session date."""

    @abstractmethod
    def get_intraday(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, pd.DataFrame]:
        """Split-adjusted 5-minute bars indexed by tz-aware ET bar-start time."""


def completed_bars(bars: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Drop any 5-minute bar that has not closed yet as of `now` (prevents repainting)."""
    if bars.empty:
        return bars
    return bars[bars.index <= pd.Timestamp(now) - pd.Timedelta(minutes=BAR_MINUTES)]
