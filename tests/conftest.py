from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from signal_agent.config import ET, Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(db_path=str(tmp_path / "db.sqlite"), events_path=str(tmp_path / "events.yaml"), data_provider="synthetic")


def make_bars(day="2026-12-16", n=40, start_price=100.0, step=0.05, volume=1000.0, start="09:30"):
    idx = pd.date_range(pd.Timestamp(f"{day} {start}", tz=ET), periods=n, freq="5min")
    # zig-zag trend: 3 parts with the trend, 2.6 against, so RSI stays in a realistic band.
    # The last bar always moves with the trend.
    moves = np.where((np.arange(n) - (n - 1)) % 2 == 0, 3 * step, -2.6 * step)
    moves[0] = 0
    close = start_price + np.cumsum(moves)
    open_ = np.concatenate([[start_price], close[:-1]])
    high = np.maximum(open_, close) + 0.005
    low = np.minimum(open_, close) - 0.005
    return pd.DataFrame(
        {"open": open_, "high": high, "low": low, "close": close, "volume": np.full(n, volume)},
        index=idx,
    )


@pytest.fixture
def bars():
    return make_bars
