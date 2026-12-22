import os
import time
from datetime import date

import pandas as pd
import pytest
import requests

from signal_agent.data.alpaca import AlpacaDataProvider
from signal_agent.data.base import completed_bars
from signal_agent.universe import load_sp500, parse

BUNDLED = "config/sp500.csv"


class Response:
    def __init__(self, text="", payload=None):
        self.text, self._payload = text, payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


class Http:
    def __init__(self, *responses):
        self.responses, self.calls, self.headers = list(responses), [], {}

    def get(self, url, **kw):
        self.calls.append({"url": url, **kw, "params": dict(kw.get("params") or {})})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_bundled_list_is_the_sp500():
    companies = parse(open(BUNDLED, encoding="utf-8").read())
    assert {"AAPL", "BRK.B", "NVDA"} <= set(companies) and "SPY" not in companies
    assert companies["GOOG"].cik == companies["GOOGL"].cik


def test_refresh_is_cached_for_a_week(tmp_path):
    cache = tmp_path / "sp500.csv"
    http = Http(Response(open(BUNDLED, encoding="utf-8").read()))
    load_sp500(BUNDLED, cache, http=http)
    load_sp500(BUNDLED, cache, http=http)
    assert len(http.calls) == 1
    old = time.time() - 8 * 24 * 3600
    os.utime(cache, (old, old))
    http.responses = [requests.ConnectionError()]
    assert len(load_sp500(BUNDLED, cache, http=http)) > 480  # old copy survives an outage


@pytest.mark.parametrize("bad", ["", "<html>oops</html>", "Symbol,Security,CIK\nAAPL,Apple,1\n"])
def test_bad_download_falls_back(tmp_path, bad):
    cache = tmp_path / "sp500.csv"
    assert len(load_sp500(BUNDLED, cache, http=Http(Response(bad)))) > 480
    assert not cache.exists()


def test_alpaca_daily_pages_and_chunks():
    row = {"t": "2026-12-15T05:00:00Z", "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 100}
    http = Http(
        Response(payload={"bars": {"S0": [row]}, "next_page_token": "x"}),
        Response(payload={"bars": {"S0": [row | {"t": "2026-12-16T05:00:00Z"}]}, "next_page_token": None}),
        Response(payload={"bars": {}, "next_page_token": None}),
    )
    out = AlpacaDataProvider("k", "s", session=http).get_daily([f"S{i}" for i in range(150)], date(2026, 12, 1), date(2026, 12, 16))
    assert list(out["S0"].index) == [pd.Timestamp("2026-12-15"), pd.Timestamp("2026-12-16")]
    assert out["S149"].empty
    assert http.calls[0]["params"]["feed"] == "sip" and http.calls[0]["params"]["adjustment"] == "split"
    assert http.calls[1]["params"]["page_token"] == "x" and "page_token" not in http.calls[2]["params"]


def test_completed_bars_drops_open_candle():
    idx = pd.date_range("2026-12-16 09:30", periods=5, freq="5min", tz="America/New_York")
    df = pd.DataFrame({"close": range(5)}, index=idx)
    assert len(completed_bars(df, pd.Timestamp("2026-12-16 09:52", tz="America/New_York"))) == 4
