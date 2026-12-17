"""Macro-event and earnings blackouts.

Free, reliable macro/earnings calendars are scarce, so the source of truth is a
YAML file (config/events.yaml) that you update weekly. The pre-market job
reloads it every morning.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from .config import ET


@dataclass(frozen=True)
class MacroEvent:
    name: str
    at: datetime  # ET


@dataclass
class EventCalendar:
    macro: list[MacroEvent]
    earnings: dict[str, list[date]]

    @classmethod
    def load(cls, path: str | Path) -> "EventCalendar":
        p = Path(path)
        if not p.exists():
            return cls(macro=[], earnings={})
        doc = yaml.safe_load(p.read_text()) or {}
        macro = []
        for item in doc.get("macro", []) or []:
            at = datetime.fromisoformat(str(item["at"]))
            at = at.replace(tzinfo=ET) if at.tzinfo is None else at.astimezone(ET)
            macro.append(MacroEvent(name=str(item["name"]), at=at))
        earnings: dict[str, list[date]] = {}
        for sym, dates in (doc.get("earnings", {}) or {}).items():
            earnings[str(sym).upper()] = [d if isinstance(d, date) else date.fromisoformat(str(d)) for d in dates]
        return cls(macro=macro, earnings=earnings)

    def macro_blackout(self, now: datetime, window_mins: int) -> MacroEvent | None:
        w = timedelta(minutes=window_mins)
        for ev in self.macro:
            if ev.at - w <= now <= ev.at + w:
                return ev
        return None

    def has_earnings(self, symbol: str, now: datetime, lookahead_hours: int = 24) -> bool:
        """True if `symbol` reports today or within the next `lookahead_hours`."""
        today = now.astimezone(ET).date()
        horizon = (now + timedelta(hours=lookahead_hours)).astimezone(ET).date()
        return any(today <= d <= horizon for d in self.earnings.get(symbol.upper(), []))
