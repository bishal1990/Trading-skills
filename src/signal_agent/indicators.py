"""Indicators computed on completed 5-minute OHLCV bars.

Bars are a DataFrame indexed by tz-aware bar *start* timestamps (ET) with
columns open, high, low, close, volume. Every function only looks backwards,
so the value on bar t uses bars <= t (no lookahead / no repainting).
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def session_vwap(bars: pd.DataFrame) -> pd.Series:
    """VWAP anchored to each calendar session (resets daily)."""
    typical = (bars["high"] + bars["low"] + bars["close"]) / 3.0
    pv = typical * bars["volume"]
    day = bars.index.date
    cum_pv = pv.groupby(day).cumsum()
    cum_v = bars["volume"].groupby(day).cumsum()
    return (cum_pv / cum_v.replace(0, np.nan)).ffill()


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    out = 100 - 100 / (1 + rs)
    return out.fillna(100.0).where(loss.notna(), np.nan)


def atr(bars: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = bars["close"].shift(1)
    tr = pd.concat(
        [
            bars["high"] - bars["low"],
            (bars["high"] - prev_close).abs(),
            (bars["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def rvol(volume: pd.Series, lookback: int = 20) -> pd.Series:
    """Volume of bar t divided by the SMA of the *previous* `lookback` bars."""
    baseline = volume.shift(1).rolling(lookback, min_periods=lookback).mean()
    return volume / baseline.replace(0, np.nan)


def add_indicators(bars: pd.DataFrame, s) -> pd.DataFrame:
    """Return a copy of `bars` with all strategy indicators attached."""
    df = bars.copy()
    df["vwap"] = session_vwap(df)
    df["ema_fast"] = ema(df["close"], s.ema_fast)
    df["ema_slow"] = ema(df["close"], s.ema_slow)
    df["rsi"] = rsi(df["close"], s.rsi_period)
    df["atr"] = atr(df, s.atr_period)
    df["rvol"] = rvol(df["volume"], s.rvol_lookback)
    return df
