"""Mark Minervini's trend template and volatility contraction pattern (VCP) on daily bars.

1. Trend template: eight conditions that define a Stage 2 uptrend.
2. VCP: a base whose pullbacks get smaller from left to right while volume dries up.
   The pivot is the high of the last pullback.
3. Breakout: a close above the pivot on heavy volume, no more than 5% above it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

BUY, SETUP, TREND, NONE = "BUY", "SETUP", "TREND", "NONE"


@dataclass(frozen=True)
class Base:
    pivot: float
    low: float  # low of the final contraction
    depths: tuple[float, ...]  # pullback depths, oldest first
    days: int


@dataclass
class Evaluation:
    symbol: str
    day: date
    status: str = NONE
    reasons: list[str] = field(default_factory=list)  # rules that failed
    metrics: dict = field(default_factory=dict)
    base: Base | None = None


def trend_template(row: pd.Series, rs: int | None, s) -> list[str]:
    """Return the names of the failed conditions (empty means a Stage 2 uptrend)."""
    c = row["close"]
    checks = {
        "above_150_200_sma": c > row["sma150"] and c > row["sma200"],
        "sma150_above_sma200": row["sma150"] > row["sma200"],
        "sma200_rising_1_month": row["sma200"] > row["sma200_month_ago"],
        "sma50_above_150_200": row["sma50"] > row["sma150"] and row["sma50"] > row["sma200"],
        "above_sma50": c > row["sma50"],
        "30pct_above_52w_low": c >= row["low_52w"] * (1 + s.min_above_low_pct),
        "within_25pct_of_52w_high": c >= row["high_52w"] * (1 - s.max_below_high_pct),
        "rs_rating": rs is not None and rs >= s.min_rs_rating,
    }
    return [name for name, ok in checks.items() if not ok]


def find_contractions(high: np.ndarray, low: np.ndarray, min_depth: float) -> list[tuple[int, int, float]]:
    """Split a window into successive pullbacks as (high index, low index, depth).

    Start at the highest high, go to the lowest low after it, then repeat on what remains.
    """
    out, start = [], 0
    while start < len(high) - 1:
        i = start + int(np.argmax(high[start:]))
        if i >= len(high) - 1:
            break
        j = i + 1 + int(np.argmin(low[i + 1 :]))
        depth = 1 - low[j] / high[i]
        if depth < min_depth:
            break
        out.append((i, j, float(depth)))
        start = j + 1
    return out


def find_base(df: pd.DataFrame, end: int, s) -> tuple[Base | None, str | None]:
    """Look for a VCP in the bars before position `end` (exclusive). Returns (base, failed rule)."""
    window = df.iloc[max(0, end - s.base_max_days) : end]
    high, low, vol = (window[c].to_numpy() for c in ("high", "low", "volume"))
    legs = find_contractions(high, low, s.min_contraction_pct)
    if len(legs) < s.min_contractions:
        return None, "too_few_contractions"
    if len(legs) > s.max_contractions:
        return None, "too_many_contractions"
    days = len(window) - legs[0][0]
    if days < s.base_min_days:
        return None, "base_too_short"
    depths = tuple(d for _, _, d in legs)
    if depths[0] > s.max_base_depth_pct:
        return None, "base_too_deep"
    if depths[-1] > s.max_final_contraction_pct or depths[-1] > depths[0] * s.tightening_ratio:
        return None, "not_tight_enough"
    if vol[-5:].mean() >= vol[-50:].mean():
        return None, "volume_not_drying_up"
    i, j, _ = legs[-1]
    return Base(pivot=float(high[i]), low=float(low[j]), depths=depths, days=days), None


def evaluate(symbol: str, df: pd.DataFrame | None, day: date, rs: int | None, s, earnings_soon: bool = False) -> Evaluation:
    """Judge `symbol` at the close of `day`; bars after `day` are never read."""
    ev = Evaluation(symbol, day)
    end = 0 if df is None else int(df.index.searchsorted(pd.Timestamp(day), side="right"))
    if end == 0 or df.index[end - 1].date() != day:
        ev.reasons = ["missing_or_stale_bar"]
        return ev
    row = df.iloc[end - 1]
    if not row["volume"] > 0:
        ev.reasons = ["zero_volume"]
        return ev
    if row[["sma200_month_ago", "high_52w", "vol50_prior", "rs_score"]].isna().any():
        ev.reasons = ["under_1_year_of_history"]
        return ev
    volume_ratio = row["volume"] / row["vol50_prior"] if row["vol50_prior"] > 0 else 0.0
    ev.metrics = {"close": float(row["close"]), "rs": rs, "volume_ratio": round(float(volume_ratio), 2)}

    ev.reasons = trend_template(row, rs, s)
    if ev.reasons:
        return ev
    ev.status = TREND

    # The base has to exist before today, so today's bar can't define its own pivot.
    base, _ = find_base(df, end - 1, s)
    if base is not None and row["close"] > base.pivot:
        ev.base = base
        if volume_ratio < s.breakout_volume_ratio:
            ev.reasons.append("breakout_volume_too_low")
        if row["close"] > base.pivot * (1 + s.max_chase_pct):
            ev.reasons.append("extended_past_pivot")
        if earnings_soon:
            ev.reasons.append("earnings_soon")
        if not ev.reasons:
            ev.status = BUY
    else:
        # No breakout today: is there a base, today's bar included, that could break out next?
        ev.base, why = find_base(df, end, s)
        if ev.base is None:
            ev.reasons.append(why)
        else:
            ev.status = SETUP
    if ev.base is not None:
        b = ev.base
        ev.metrics |= {"pivot": b.pivot, "base_low": b.low, "contractions": [round(d, 3) for d in b.depths], "base_days": b.days}
    return ev


def market_uptrend(df: pd.DataFrame | None, day: date) -> bool:
    """New buys need the benchmark above its 50- and 200-day averages. Missing data blocks buys."""
    if df is None:
        return False
    end = int(df.index.searchsorted(pd.Timestamp(day), side="right"))
    if end == 0 or df.index[end - 1].date() != day:
        return False
    row = df.iloc[end - 1]
    return bool(row["close"] > row["sma50"] and row["close"] > row["sma200"])
