"""Optional earnings dates from config/events.yaml, reloaded before every scan."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import yaml


@dataclass
class EarningsCalendar:
    earnings: dict[str, list[date]]

    @classmethod
    def load(cls, path: str | Path) -> "EarningsCalendar":
        p = Path(path)
        doc = (yaml.safe_load(p.read_text()) or {}) if p.exists() else {}
        return cls(
            {
                str(sym).upper(): [d if isinstance(d, date) else date.fromisoformat(str(d)) for d in dates or []]
                for sym, dates in (doc.get("earnings") or {}).items()
            }
        )

    def reports_soon(self, symbol: str, day: date, days: int) -> bool:
        return any(day <= d <= day + timedelta(days=days) for d in self.earnings.get(symbol, []))
