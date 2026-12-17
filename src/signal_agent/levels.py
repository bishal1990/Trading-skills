"""Daily key levels: PDH/PDL, PMH/PML, ORH/ORL."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import pandas as pd

from .data.base import premarket, regular_session


@dataclass
class KeyLevels:
    pdh: float | None = None
    pdl: float | None = None
    pmh: float | None = None
    pml: float | None = None
    orh: float | None = None
    orl: float | None = None

    def resistance(self) -> list[float]:
        return [x for x in (self.pdh, self.pmh, self.orh) if x is not None]

    def support(self) -> list[float]:
        return [x for x in (self.pdl, self.pml, self.orl) if x is not None]

    def as_dict(self) -> dict:
        return asdict(self)


def _hi_lo(df: pd.DataFrame) -> tuple[float | None, float | None]:
    if df.empty:
        return None, None
    return float(df["high"].max()), float(df["low"].min())


def previous_day_levels(bars: pd.DataFrame, prev_open: datetime, prev_close: datetime) -> tuple[float | None, float | None]:
    return _hi_lo(regular_session(bars, prev_open, prev_close))


def premarket_levels(bars: pd.DataFrame, today_open: datetime) -> tuple[float | None, float | None]:
    return _hi_lo(premarket(bars, today_open))


def opening_range(bars: pd.DataFrame, today_open: datetime, minutes: int = 15) -> tuple[float | None, float | None]:
    end = today_open + timedelta(minutes=minutes)
    return _hi_lo(bars[(bars.index >= pd.Timestamp(today_open)) & (bars.index < pd.Timestamp(end))])
