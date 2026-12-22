"""S&P 500 membership.

A dated copy ships in config/sp500.csv. When SP500_REFRESH is on, the agent downloads the
current list once a week and caches it next to the database. A download that fails or looks
wrong is ignored, and the last good list is used.
"""
from __future__ import annotations

import csv
import io
import logging
import re
import time
from dataclasses import dataclass
from pathlib import Path

import requests

log = logging.getLogger(__name__)
SOURCE_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
MAX_AGE_SECONDS = 7 * 24 * 3600
_TICKER = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


@dataclass(frozen=True)
class Company:
    symbol: str
    name: str
    cik: str  # shared by share classes of one company, e.g. GOOG and GOOGL


def parse(text: str) -> dict[str, Company]:
    """Parse a constituents CSV; raise ValueError if it can't be the full index."""
    out = {}
    for row in csv.DictReader(io.StringIO(text)):
        sym = (row.get("Symbol") or "").strip().upper()
        if not _TICKER.match(sym):
            raise ValueError(f"unexpected ticker {sym!r}")
        out[sym] = Company(sym, (row.get("Security") or sym).strip(), (row.get("CIK") or sym).strip().lstrip("0"))
    if not 480 <= len(out) <= 520:
        raise ValueError(f"expected about 500 companies, got {len(out)}")
    return out


def load_sp500(bundled: str, cache: str | Path, refresh: bool = True, http=requests) -> dict[str, Company]:
    cache = Path(cache)
    fresh = cache.exists() and time.time() - cache.stat().st_mtime < MAX_AGE_SECONDS
    if refresh and not fresh:
        try:
            resp = http.get(SOURCE_URL, timeout=15)
            resp.raise_for_status()
            companies = parse(resp.text)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(resp.text, encoding="utf-8")
            return companies
        except (requests.RequestException, ValueError, OSError) as exc:
            log.warning("S&P 500 list refresh failed (%s); using the last good copy", exc)
    if refresh and cache.exists():
        try:
            return parse(cache.read_text(encoding="utf-8"))
        except ValueError as exc:
            log.warning("Cached S&P 500 list is unusable (%s); using the bundled copy", exc)
    return parse(Path(bundled).read_text(encoding="utf-8"))
