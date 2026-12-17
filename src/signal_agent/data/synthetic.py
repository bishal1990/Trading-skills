"""Deterministic synthetic bars, for local smoke runs and tests without API keys."""
from __future__ import annotations

import zlib
from datetime import datetime

import numpy as np
import pandas as pd

from ..config import ET
from .base import COLUMNS, MarketDataProvider


class SyntheticDataProvider(MarketDataProvider):
    def __init__(self, seed: int = 7, frames: dict[str, pd.DataFrame] | None = None):
        self._seed = seed
        self._frames = frames or {}

    def get_bars(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, pd.DataFrame]:
        out = {}
        for sym in symbols:
            df = self._frames.get(sym)
            if df is None:
                df = self._generate(sym, start, end)
            out[sym] = df[(df.index >= pd.Timestamp(start)) & (df.index < pd.Timestamp(end))]
        return out

    def _generate(self, sym: str, start: datetime, end: datetime) -> pd.DataFrame:
        idx = pd.date_range(pd.Timestamp(start).tz_convert(ET).floor("5min"), pd.Timestamp(end).tz_convert(ET), freq="5min")
        idx = idx[(idx.dayofweek < 5) & (idx.hour >= 4) & (idx.hour < 20)]
        rng = np.random.default_rng(zlib.crc32(f"{sym}:{self._seed}".encode()))
        base = 50 + (sum(map(ord, sym)) % 400)
        rets = rng.normal(0.0001, 0.0015, len(idx))
        close = base * np.exp(np.cumsum(rets))
        open_ = np.concatenate([[base], close[:-1]])
        spread = np.abs(rng.normal(0, 0.001, len(idx))) * close
        high = np.maximum(open_, close) + spread
        low = np.minimum(open_, close) - spread
        regular = (idx.hour * 60 + idx.minute >= 570) & (idx.hour < 16)
        volume = rng.integers(20_000, 120_000, len(idx)) * np.where(regular, 5, 1)
        return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume.astype(float)}, index=idx)[COLUMNS]
