"""Daily indicators. Every value on bar t uses only bars <= t (no lookahead)."""
from __future__ import annotations

import pandas as pd

YEAR = 252


def add_indicators(bars: pd.DataFrame) -> pd.DataFrame:
    df = bars.copy()
    close = df["close"]
    for n in (50, 150, 200):
        df[f"sma{n}"] = close.rolling(n).mean()
    df["sma200_month_ago"] = df["sma200"].shift(22)
    df["high_52w"] = df["high"].rolling(YEAR).max()
    df["low_52w"] = df["low"].rolling(YEAR).min()
    # Average of the 50 bars *before* this one, so a breakout is not compared with itself.
    df["vol50_prior"] = df["volume"].shift(1).rolling(50).mean()
    # Weighted 12-month performance; the latest quarter counts double.
    df["rs_score"] = 2 * close.pct_change(63) + close.pct_change(126) + close.pct_change(189) + close.pct_change(YEAR)
    return df


def rs_ratings(scores: dict[str, float]) -> dict[str, int]:
    """Percentile rank (1-99) of each score among the companies scanned."""
    s = pd.Series(scores, dtype=float).dropna()
    if len(s) < 2:
        return {sym: 50 for sym in s.index}
    pct = (s.rank() - 1) / (len(s) - 1)
    return (1 + pct * 98).round().astype(int).to_dict()
