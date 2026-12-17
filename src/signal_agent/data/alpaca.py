"""Alpaca Market Data v2 (works with free paper-trading keys; IEX feed by default)."""
from __future__ import annotations

from datetime import datetime

import pandas as pd
import requests

from ..config import ET
from .base import COLUMNS, MarketDataProvider

BASE_URL = "https://data.alpaca.markets/v2"


class AlpacaDataProvider(MarketDataProvider):
    def __init__(self, key_id: str, secret: str, feed: str = "iex", session: requests.Session | None = None):
        if not key_id or not secret:
            raise ValueError("ALPACA_API_KEY_ID and ALPACA_API_SECRET_KEY are required for DATA_PROVIDER=alpaca")
        self._http = session or requests.Session()
        self._http.headers.update({"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret})
        self._feed = feed

    def get_bars(self, symbols: list[str], start: datetime, end: datetime) -> dict[str, pd.DataFrame]:
        raw: dict[str, list[dict]] = {s: [] for s in symbols}
        params = {
            "symbols": ",".join(symbols),
            "timeframe": "5Min",
            "start": start.astimezone(ET).isoformat(),
            "end": end.astimezone(ET).isoformat(),
            "feed": self._feed,
            "adjustment": "raw",
            "limit": 10000,
        }
        while True:
            resp = self._http.get(f"{BASE_URL}/stocks/bars", params=params, timeout=15)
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
        return pd.DataFrame(columns=COLUMNS, index=pd.DatetimeIndex([], tz=ET))
    df = pd.DataFrame(rows).rename(columns={"t": "time", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
    df.index = pd.to_datetime(df["time"], utc=True).dt.tz_convert(ET)
    df.index.name = None
    return df[COLUMNS].astype(float).sort_index()
