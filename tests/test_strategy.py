from datetime import datetime

import pandas as pd

from signal_agent.config import ET
from signal_agent.events import EventCalendar, MacroEvent
from signal_agent.indicators import add_indicators
from signal_agent.levels import KeyLevels
from signal_agent.strategy import CALL, PUT, evaluate, near_wall, regime_ok, time_window

from .conftest import make_bars

OPEN = datetime(2026, 12, 16, 9, 30, tzinfo=ET)
CLOSE = datetime(2026, 12, 16, 16, 0, tzinfo=ET)


def _trend_frame(settings, step=0.05, n=40, last_volume=2500.0):
    df = make_bars(n=n, step=step)
    df.iloc[-1, df.columns.get_loc("volume")] = last_volume
    return add_indicators(df, settings)


def _now_after(df):
    return (df.index[-1] + pd.Timedelta(minutes=5, seconds=3)).to_pydatetime()


def _eval(settings, df, bench=None, levels=None, events=None, now=None):
    now = now or _now_after(df)
    return evaluate(
        "NVDA", df, now=now, session_open=OPEN, session_close=CLOSE,
        benchmarks=bench if bench is not None else {"SPY": df, "QQQ": df},
        levels=levels or KeyLevels(), events=events or EventCalendar([], {}), s=settings,
    )


def test_time_window(settings):
    assert time_window(datetime(2026, 12, 16, 9, 40, tzinfo=ET), OPEN, CLOSE, settings).reason == "opening_buffer"
    assert time_window(datetime(2026, 12, 16, 12, 0, tzinfo=ET), OPEN, CLOSE, settings).midday
    assert time_window(datetime(2026, 12, 16, 15, 35, tzinfo=ET), OPEN, CLOSE, settings).reason == "late_day_cutoff"
    early = datetime(2026, 11, 27, 13, 0, tzinfo=ET)
    assert time_window(datetime(2026, 11, 27, 12, 45, tzinfo=ET), early.replace(hour=9, minute=30), early, settings).reason == "late_day_cutoff"


def test_clean_uptrend_fires_call(settings):
    df = _trend_frame(settings, n=34)  # last bar 12:15 start -> midday rules apply
    ev = _eval(settings, df)
    assert ev.passed, ev.reasons
    assert ev.direction == CALL


def test_downtrend_fires_put(settings):
    df = _trend_frame(settings, step=-0.05, n=28)
    ev = _eval(settings, df)
    assert ev.direction == PUT and ev.passed, ev.reasons


def test_low_rvol_blocks(settings):
    df = _trend_frame(settings, n=28, last_volume=1000)
    ev = _eval(settings, df)
    assert not ev.passed and ev.reasons[0].startswith("rvol_below")


def test_stale_bar_is_rejected(settings):
    df = _trend_frame(settings, n=28)
    later = _now_after(df) + pd.Timedelta(minutes=15)
    assert _eval(settings, df, now=later).reasons == ["stale_or_missing_bar"]


def test_macro_blackout(settings):
    df = _trend_frame(settings, n=28)
    now = _now_after(df)
    cal = EventCalendar([MacroEvent("CPI", now + pd.Timedelta(minutes=10))], {})
    assert _eval(settings, df, events=cal).reasons[0] == "macro_blackout:CPI"


def test_earnings_blackout(settings):
    df = _trend_frame(settings, n=28)
    cal = EventCalendar([], {"NVDA": [df.index[-1].date()]})
    assert _eval(settings, df, events=cal).reasons == ["earnings_blackout"]


def test_regime_against_blocks_call(settings):
    df = _trend_frame(settings, n=28)
    down = _trend_frame(settings, step=-0.05, n=28)
    ev = _eval(settings, df, bench={"SPY": down, "QQQ": down})
    assert ev.reasons[0].startswith("regime_against")


def test_regime_one_vs_both(settings):
    up = _trend_frame(settings, n=28)
    down = _trend_frame(settings, step=-0.05, n=28)
    assert regime_ok(CALL, {"SPY": up, "QQQ": down}, "one", settings)[0]
    assert not regime_ok(CALL, {"SPY": up, "QQQ": down}, "both", settings)[0]


def test_near_wall(settings):
    lv = KeyLevels(pdh=100.10, pdl=99.0)
    assert near_wall(CALL, 100.0, 1.0, lv, settings) == 100.10  # just under PDH
    assert near_wall(CALL, 100.2, 1.0, lv, settings) is None  # closed above -> confirmed
    assert near_wall(PUT, 99.05, 0.1, lv, settings) == 99.0


def test_overextension_blocks(settings):
    df = _trend_frame(settings, n=28)
    stretched = df["close"].iloc[-1] + 3 * df["atr"].iloc[-1]
    df.iloc[-1, df.columns.get_loc("close")] = stretched
    df.iloc[-1, df.columns.get_loc("high")] = stretched
    assert "overextended_from_vwap" in _eval(settings, df).reasons
