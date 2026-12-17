"""Pre-trade gates and the 5-minute entry strategy.

Order of evaluation for each ticker on each completed bar:

1. Data quality      - bars present, not halted, last bar volume > 0, enough history
2. Time of day       - opening buffer, late-day cutoff, midday chop flag
3. Blackouts         - macro window (global) and earnings (per ticker)
4. Trend             - close vs VWAP and 3-bar VWAP slope picks CALL / PUT bias
5. Momentum          - EMA(9) vs EMA(21) and RSI(14) band
6. Trigger           - completed candle closes beyond the prior candle's high/low
7. Regime            - SPY / QQQ VWAP confluence (`one` or `both`; `both` at midday)
8. Key levels        - no CALL just under PDH/PMH/ORH, no PUT just above PDL/PML/ORL
9. RVOL              - >= 1.2x (1.5x at midday) of the prior 20-bar average
10. Extension        - |close - VWAP| <= 2 * ATR(14)

A signal fires only if every gate passes. Every evaluation (pass or fail) is
returned with its reasons so it can be logged for the post-market journal.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from .config import ET, Settings
from .events import EventCalendar
from .levels import KeyLevels

CALL = "CALL"
PUT = "PUT"
MIN_BARS = 25  # enough for EMA21 / ATR14 / RVOL20 to be meaningful


@dataclass
class Evaluation:
    symbol: str
    bar_time: datetime | None
    direction: str | None = None
    passed: bool = False
    reasons: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def fail(self, reason: str) -> "Evaluation":
        self.reasons.append(reason)
        self.passed = False
        return self


@dataclass
class TimeWindow:
    tradable: bool
    midday: bool
    reason: str | None = None


def time_window(now: datetime, session_open: datetime, session_close: datetime, s: Settings) -> TimeWindow:
    now = now.astimezone(ET)
    if now < session_open + timedelta(minutes=s.opening_buffer_mins):
        return TimeWindow(False, False, "opening_buffer")
    cutoff = min(datetime.combine(now.date(), s.late_cutoff, tzinfo=ET), session_close - timedelta(minutes=30))
    if now > cutoff:
        return TimeWindow(False, False, "late_day_cutoff")
    t = now.time()
    return TimeWindow(True, s.midday_start <= t < s.midday_end)


def vwap_slope(df: pd.DataFrame, bars: int = 3) -> int:
    """+1 if VWAP strictly rising over the last `bars` bars, -1 if strictly falling, else 0."""
    v = df["vwap"].iloc[-bars:]
    if len(v) < bars:
        return 0
    diffs = v.diff().iloc[1:]
    if (diffs > 0).all():
        return 1
    if (diffs < 0).all():
        return -1
    return 0


def regime_ok(direction: str, benchmarks: dict[str, pd.DataFrame], mode: str, s: Settings) -> tuple[bool, dict]:
    """Benchmark confluence. `benchmarks` holds indicator frames for SPY / QQQ."""
    detail = {}
    aligned = []
    for sym, df in benchmarks.items():
        if df is None or len(df) < 3:
            detail[sym] = "no_data"
            aligned.append(False)
            continue
        last = df.iloc[-1]
        step = df["vwap"].iloc[-1] - df["vwap"].iloc[-2]
        steep = abs(step) > s.steep_slope_atr_frac * (last["atr"] if pd.notna(last["atr"]) else float("inf"))
        if direction == CALL:
            ok = last["close"] > last["vwap"] and not (steep and step < 0)
        else:
            ok = last["close"] < last["vwap"] and not (steep and step > 0)
        detail[sym] = "aligned" if ok else "against"
        aligned.append(ok)
    passed = all(aligned) if mode == "both" else any(aligned)
    return passed, detail


def near_wall(direction: str, close: float, atr_value: float, levels: KeyLevels, s: Settings) -> float | None:
    """Return the level that blocks the trade, or None.

    CALL: blocked if close sits *below* a resistance level within the buffer
    (a close above it counts as confirmation). PUT is the mirror image.
    """
    buffer = max(close * s.level_proximity_pct, s.level_proximity_atr * atr_value)
    if direction == CALL:
        for lvl in levels.resistance():
            if close < lvl and (lvl - close) <= buffer:
                return lvl
    else:
        for lvl in levels.support():
            if close > lvl and (close - lvl) <= buffer:
                return lvl
    return None


def evaluate(
    symbol: str,
    df: pd.DataFrame | None,
    *,
    now: datetime,
    session_open: datetime,
    session_close: datetime,
    benchmarks: dict[str, pd.DataFrame],
    levels: KeyLevels,
    events: EventCalendar,
    s: Settings,
    halted: bool = False,
) -> Evaluation:
    """Evaluate one ticker. `df` must contain only completed bars with indicators attached."""
    bar_time = df.index[-1].to_pydatetime() if df is not None and len(df) else None
    ev = Evaluation(symbol=symbol, bar_time=bar_time)

    # 1. data quality
    if df is None or df.empty:
        return ev.fail("no_bars")
    if halted:
        return ev.fail("halted")
    expected_last = pd.Timestamp(now).tz_convert(ET).floor("5min") - pd.Timedelta(minutes=5)
    if df.index[-1] < expected_last:
        return ev.fail("stale_or_missing_bar")
    last = df.iloc[-1]
    if not last["volume"] > 0:
        return ev.fail("zero_volume")
    session_bars = df[df.index >= pd.Timestamp(session_open)]
    if len(df) < MIN_BARS or len(session_bars) < 3:
        return ev.fail("insufficient_history")
    if last[["vwap", "atr", "rvol", "rsi"]].isna().any():
        return ev.fail("indicators_not_ready")

    close, vwap, atr_v = float(last["close"]), float(last["vwap"]), float(last["atr"])
    ev.metrics = {
        "close": close,
        "vwap": vwap,
        "atr": atr_v,
        "rvol": float(last["rvol"]),
        "rsi": float(last["rsi"]),
        "ema_fast": float(last["ema_fast"]),
        "ema_slow": float(last["ema_slow"]),
    }

    # 2. time of day
    tw = time_window(now, session_open, session_close, s)
    ev.metrics["midday"] = tw.midday
    if not tw.tradable:
        return ev.fail(tw.reason)

    # 3. blackouts
    macro = events.macro_blackout(now, s.macro_blackout_mins)
    if macro:
        return ev.fail(f"macro_blackout:{macro.name}")
    if events.has_earnings(symbol, now, s.earnings_lookahead_hours):
        return ev.fail("earnings_blackout")

    # 4. trend (picks direction)
    slope = vwap_slope(session_bars)
    if close > vwap and slope > 0:
        ev.direction = CALL
    elif close < vwap and slope < 0:
        ev.direction = PUT
    else:
        return ev.fail("no_vwap_trend")

    # 5. momentum
    rsi_v = ev.metrics["rsi"]
    if ev.direction == CALL:
        if not last["ema_fast"] > last["ema_slow"]:
            return ev.fail("ema_not_aligned")
        if not s.rsi_call_min <= rsi_v <= s.rsi_call_max:
            return ev.fail("rsi_out_of_band")
    else:
        if not last["ema_fast"] < last["ema_slow"]:
            return ev.fail("ema_not_aligned")
        if not s.rsi_put_min <= rsi_v <= s.rsi_put_max:
            return ev.fail("rsi_out_of_band")

    # 6. trigger candle
    prev = df.iloc[-2]
    if ev.direction == CALL and not (close > prev["high"] and close > last["open"]):
        return ev.fail("no_trigger")
    if ev.direction == PUT and not (close < prev["low"] and close < last["open"]):
        return ev.fail("no_trigger")

    # 7. regime
    mode = "both" if tw.midday else s.regime_mode
    ok, detail = regime_ok(ev.direction, benchmarks, mode, s)
    ev.metrics["regime"] = detail
    if not ok:
        return ev.fail(f"regime_against({mode})")

    # 8. key levels
    wall = near_wall(ev.direction, close, atr_v, levels, s)
    if wall is not None:
        ev.metrics["wall"] = wall
        return ev.fail("near_key_level")

    # 9. RVOL
    need = s.rvol_midday_min if tw.midday else s.rvol_min
    if ev.metrics["rvol"] < need:
        return ev.fail(f"rvol_below_{need}")

    # 10. extension
    if abs(close - vwap) > s.max_vwap_ext_atr * atr_v:
        return ev.fail("overextended_from_vwap")

    ev.passed = True
    return ev

