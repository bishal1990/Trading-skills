import numpy as np
import pandas as pd
import pytest

from signal_agent.broker import PaperBrokerClient
from signal_agent.config import Settings
from signal_agent.data.synthetic import SyntheticDataProvider
from signal_agent.db import Database
from signal_agent.engine import Engine
from signal_agent.market_calendar import MarketCalendar
from signal_agent.notifier import Notifier
from signal_agent.universe import Company

END = "2026-12-16"  # a Wednesday; the breakout day in `breakout_bars`


def frame(close, volume, end=END, wick=0.002):
    close = np.asarray(close, dtype=float)
    idx = pd.bdate_range(end=end, periods=len(close))
    open_ = np.concatenate([[close[0]], close[:-1]])
    return pd.DataFrame(
        {"open": open_, "high": np.maximum(open_, close) * (1 + wick), "low": np.minimum(open_, close) * (1 - wick), "close": close, "volume": np.asarray(volume, dtype=float)},
        index=idx,
    )


def breakout_bars(breakout_volume=3e6, breakout_close=103.5):
    """A year-long advance, then pullbacks of about 15%, 8% and 4% on fading volume, then a breakout."""
    advance = np.linspace(50, 100, 300)
    base = np.concatenate(
        [np.linspace(100, 85, 13)[1:], np.linspace(85, 99, 13)[1:], np.linspace(99, 91, 9)[1:], np.linspace(91, 98.5, 9)[1:], np.linspace(98.5, 95, 6)[1:], np.linspace(95, 98, 5)[1:]]
    )
    volume = np.concatenate([np.full(300, 1.5e6), np.linspace(1.4e6, 5e5, len(base)), [breakout_volume]])
    return frame(np.concatenate([advance, base, [breakout_close]]), volume)


def steady(start, stop, n=350):
    return frame(np.linspace(start, stop, n), np.full(n, 1e6))


class Recorder(Notifier):
    def __init__(self):
        self.sent = []

    def send(self, text):
        self.sent.append(text)
        return True


@pytest.fixture(scope="session")
def calendar():
    return MarketCalendar()


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=str(tmp_path / "db.sqlite"), events_path=str(tmp_path / "events.yaml"), data_provider="synthetic", sp500_refresh=False)


@pytest.fixture
def make_engine(settings, calendar):
    def make(frames, ciks=None, s=settings):
        universe = {sym: Company(sym, sym, (ciks or {}).get(sym, sym)) for sym in frames if sym != "SPY"}
        db = Database(":memory:", s.account_size)
        return Engine(s, SyntheticDataProvider(frames=frames), PaperBrokerClient(db, s), db, Recorder(), universe, calendar)

    return make


@pytest.fixture
def market():
    """SPY rising, one breakout, and weaker companies that give it a high relative strength."""
    return {"SPY": steady(400, 500), "WIN": breakout_bars(), **{f"LAG{c}": steady(100, 100 + n) for n, c in enumerate("ABCD")}}
