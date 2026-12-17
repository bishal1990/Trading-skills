import numpy as np
import pandas as pd

from signal_agent.config import ET
from signal_agent.data.base import completed_bars
from signal_agent.indicators import atr, rvol, session_vwap

from .conftest import make_bars


def test_vwap_resets_each_session():
    a = make_bars("2026-12-15", n=10, start_price=50)
    b = make_bars("2026-12-16", n=10, start_price=200)
    v = session_vwap(pd.concat([a, b]))
    first_today = b.iloc[0]
    assert np.isclose(v.loc[b.index[0]], (first_today.high + first_today.low + first_today.close) / 3)


def test_rvol_uses_only_prior_bars():
    df = make_bars(n=25)
    df.iloc[-1, df.columns.get_loc("volume")] = 3000
    r = rvol(df["volume"], 20)
    assert np.isclose(r.iloc[-1], 3.0)  # 3000 vs prior 20-bar avg of 1000


def test_indicators_do_not_repaint():
    df = make_bars(n=40)
    full = atr(df, 14)
    partial = atr(df.iloc[:30], 14)
    assert np.allclose(full.iloc[:30].dropna(), partial.dropna())


def test_completed_bars_drops_open_candle():
    df = make_bars(n=5)  # 09:30 .. 09:50 starts
    now = pd.Timestamp("2026-12-16 09:52", tz=ET).to_pydatetime()
    out = completed_bars(df, now)
    assert out.index[-1] == pd.Timestamp("2026-12-16 09:45", tz=ET)
