"""Market data provider interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta

import pandas as pd

BAR_MINUTES = 5
COLUMNS = ["open", "high", "low", "close", "volume"]


class MarketDataProvider(ABC):
    @abstractmethod
    def get_bars(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, pd.DataFrame]:
        """5-minute bars (including extended hours) indexed by tz-aware ET bar-start time."""

    def is_halted(self, symbol: str) -> bool:  # pragma: no cover - provider specific
        return False


def completed_bars(bars: pd.DataFrame, now: datetime) -> pd.DataFrame:
    """Drop any bar that has not closed yet as of `now` (prevents repainting)."""
    if bars.empty:
        return bars
    cutoff = pd.Timestamp(now) - pd.Timedelta(minutes=BAR_MINUTES)
    return bars[bars.index <= cutoff]


def regular_session(bars: pd.DataFrame, open_: datetime, close: datetime) -> pd.DataFrame:
    return bars[(bars.index >= pd.Timestamp(open_)) & (bars.index < pd.Timestamp(close))]


def premarket(bars: pd.DataFrame, open_: datetime) -> pd.DataFrame:
    start = pd.Timestamp(open_).normalize() + pd.Timedelta(hours=4)
    return bars[(bars.index >= start) & (bars.index < pd.Timestamp(open_))]


def lookback_start(now: datetime, days: int = 5) -> datetime:
    return now - timedelta(days=days)
