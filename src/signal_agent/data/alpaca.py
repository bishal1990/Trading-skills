"""Alpaca Market Data v2, usable with free paper-trading keys.

Daily bars use the consolidated (SIP) feed, because breakout rules depend on true volume and
IEX alone carries only a few percent of it. Free accounts may query SIP data once it is 15
minutes old, so requests never ask for anything newer than 16 minutes.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pandas as pd
import requests

from ..config import ET
from .base import COLUMNS, MarketDataProvider

BASE_URL = "https://data.alpaca.markets/v2"
CHUNK = 100
SIP_DELAY = timedelta(minutes=16)


class AlpacaDataProvider(MarketDataProvider):
    def __init__(self, key_id: str, secret: str, daily_feed: str = "sip", intraday_feed: str = "iex", session: requests.Session | None = None):
        if not key_id or not secret:
            raise ValueError("ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY are required for DATA_PROVIDER=alpaca")
        self._http = session or requests.Session()
        self._http.headers.update({"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret})
        self._daily_feed = daily_feed
        self._intraday_feed = intraday_feed

    def get_daily(self, symbols: list[str], start: date, end: date) -> dict[str, pd.DataFrame]:
        last = min(datetime.combine(end, time(23, 59), tzinfo=ET), datetime.now(ET) - SIP_DELAY)
        frames = self._bars(symbols, "1Day", datetime.combine(start, time(), tzinfo=ET), last, self._daily_feed)
        for df in frames.values():
            df.index = df.index.tz_localize(None).normalize()
        return frames

    def get_intraday(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, pd.DataFrame]:
        return self._bars(symbols, "5Min", start, end, self._intraday_feed)

    def _bars(self, symbols: list[str], timeframe: str, start: datetime, end: datetime, feed: str) -> dict[str, pd.DataFrame]:
        raw: dict[str, list[dict]] = {s: [] for s in symbols}
        for i in range(0, len(symbols), CHUNK):
            params = {
                "symbols": ",".join(symbols[i : i + CHUNK]),
                "timeframe": timeframe,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "feed": feed,
                "adjustment": "split",
                "limit": 10000,
            }
            while True:
                resp = self._http.get(f"{BASE_URL}/stocks/bars", params=params, timeout=30)
                resp.raise_for_status()
                payload = resp.json()
                for sym, rows in (payload.get("bars") or {}).items():
                    raw.setdefault(sym, []).extend(rows)
                token = payload.get("next_page_token")
                if not token:
                    break
                params["page_token"] = token
        return {sym: _to_frame(rows) for sym, rows in raw.items()}


def _to_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], tz=ET), dtype=float)
    df = pd.DataFrame(rows).rename(columns={"t": "time", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
    df.index = pd.DatetimeIndex(pd.to_datetime(df["time"], utc=True)).tz_convert(ET)
    df.index.name = None
    return df[COLUMNS].astype(float).sort_index()
