"""U.S. equity market calendar (holidays and early closes) via pandas_market_calendars."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pandas as pd

from .config import ET


@dataclass(frozen=True)
class Session:
    day: date
    open: datetime  # ET
    close: datetime  # ET

    @property
    def is_early_close(self) -> bool:
        return self.close.hour < 16


class MarketCalendar:
    def __init__(self, name: str = "NYSE"):
        import pandas_market_calendars as mcal

        self._cal = mcal.get_calendar(name)

    def session(self, day: date) -> Session | None:
        sched = self._cal.schedule(start_date=day, end_date=day)
        if sched.empty:
            return None
        row = sched.iloc[0]
        return Session(
            day=day,
            open=row["market_open"].tz_convert(ET).to_pydatetime(),
            close=row["market_close"].tz_convert(ET).to_pydatetime(),
        )

    def previous_session(self, day: date) -> Session | None:
        sched = self._cal.schedule(start_date=day - timedelta(days=10), end_date=day - timedelta(days=1))
        if sched.empty:
            return None
        return self.session(pd.Timestamp(sched.index[-1]).date())

    def is_trading_day(self, day: date) -> bool:
        return self.session(day) is not None
