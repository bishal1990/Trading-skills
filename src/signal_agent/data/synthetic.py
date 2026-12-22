"""Deterministic made-up prices, for offline smoke runs and tests. Never a guide to real results."""
from __future__ import annotations

import zlib
from datetime import date, datetime, time

import numpy as np
import pandas as pd

from ..config import ET
from .base import COLUMNS, MarketDataProvider

ORIGIN, HORIZON = "2020-01-01", "2030-12-31"


class SyntheticDataProvider(MarketDataProvider):
    def __init__(self, seed: int = 7, frames: dict[str, pd.DataFrame] | None = None):
        self._seed = seed
        self._frames = dict(frames or {})  # daily bars

    def get_daily(self, symbols: list[str], start: date, end: date) -> dict[str, pd.DataFrame]:
        return {sym: self._daily(sym).loc[pd.Timestamp(start) : pd.Timestamp(end)].copy() for sym in symbols}

    def get_intraday(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, pd.DataFrame]:
        """Each day walks in straight lines from open to low to high to close."""
        out = {}
        for sym in symbols:
            daily = self._daily(sym).loc[pd.Timestamp(start.date()) : pd.Timestamp(end.date())]
            parts = []
            for day, b in daily.iterrows():
                path = np.interp(np.arange(79), [0, 20, 58, 78], [b.open, b.low, b.high, b.close])
                idx = pd.date_range(datetime.combine(day.date(), time(9, 30), tzinfo=ET), periods=78, freq="5min")
                o, c = path[:-1], path[1:]
                parts.append(pd.DataFrame({"open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c, "volume": b.volume / 78}, index=idx))
            df = pd.concat(parts) if parts else pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], tz=ET), dtype=float)
            out[sym] = df[(df.index >= pd.Timestamp(start)) & (df.index < pd.Timestamp(end))]
        return out

    def _daily(self, sym: str) -> pd.DataFrame:
        if sym not in self._frames:
            idx = pd.bdate_range(ORIGIN, HORIZON)
            rng = np.random.default_rng(zlib.crc32(f"{sym}:{self._seed}".encode()))
            base = 50 + sum(map(ord, sym)) % 400
            # Volatility swells and fades, so some names form tightening bases.
            vol = 0.012 * (1 + 0.7 * np.sin(np.arange(len(idx)) / 35 + rng.uniform(0, 6)))
            close = base * np.exp(np.cumsum(rng.normal(rng.normal(0.0004, 0.0004), 1, len(idx)) * vol + 0.0003))
            open_ = np.concatenate([[base], close[:-1]]) * (1 + rng.normal(0, 0.002, len(idx)))
            wick = np.abs(rng.normal(0, 0.4, len(idx))) * vol * close
            volume = 2e6 * (vol / 0.012) * rng.lognormal(0, 0.3, len(idx))
            self._frames[sym] = pd.DataFrame(
                {"open": open_, "high": np.maximum(open_, close) + wick, "low": np.minimum(open_, close) - wick, "close": close, "volume": volume},
                index=idx,
            )[COLUMNS]
        return self._frames[sym]
