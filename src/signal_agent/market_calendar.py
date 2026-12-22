"""U.S. equity market calendar (holidays and early closes) via pandas_market_calendars."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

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
        found = self.sessions(day, day)
        return found[0] if found else None

    def sessions(self, start: date, end: date) -> list[Session]:
        sched = self._cal.schedule(start_date=start, end_date=end)
        return [
            Session(ts.date(), row["market_open"].tz_convert(ET).to_pydatetime(), row["market_close"].tz_convert(ET).to_pydatetime())
            for ts, row in sched.iterrows()
        ]

    def previous_session(self, day: date) -> Session:
        return self.sessions(day - timedelta(days=14), day - timedelta(days=1))[-1]

    def is_trading_day(self, day: date) -> bool:
        return self.session(day) is not None
