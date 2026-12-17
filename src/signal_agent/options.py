"""Option contract modelling for paper trading.

When no live option chain is available, the paper broker builds a synthetic
chain with Black-Scholes using a configurable implied volatility. Every fill
made from a synthetic chain is tagged `synthetic` in the ledger so the journal
never confuses it with real quotes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .config import ET

DAILY_EXPIRY_SYMBOLS = {"SPY", "QQQ", "IWM"}
MIN_T_YEARS = 1.0 / (365 * 24 * 60)  # one minute


@dataclass(frozen=True)
class OptionContract:
    underlying: str
    right: str  # "CALL" | "PUT"
    strike: float
    expiry: date
    bid: float
    ask: float
    delta: float
    iv: float
    synthetic: bool = True

    @property
    def mid(self) -> float:
        return round((self.bid + self.ask) / 2, 2)

    @property
    def spread_pct(self) -> float:
        return (self.ask - self.bid) / self.mid if self.mid > 0 else float("inf")

    @property
    def symbol(self) -> str:
        """OCC-style symbol, e.g. NVDA261218C00140000."""
        return f"{self.underlying}{self.expiry:%y%m%d}{self.right[0]}{int(round(self.strike * 1000)):08d}"


def _norm_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def years_to_expiry(now: datetime, expiry: date) -> float:
    exp_dt = datetime(expiry.year, expiry.month, expiry.day, 16, 0, tzinfo=ET)
    return max((exp_dt - now.astimezone(ET)).total_seconds() / (365 * 24 * 3600), MIN_T_YEARS)


def black_scholes(spot: float, strike: float, t: float, r: float, iv: float, right: str) -> tuple[float, float]:
    """Return (price, delta)."""
    if t <= 0 or iv <= 0:
        intrinsic = max(spot - strike, 0) if right == "CALL" else max(strike - spot, 0)
        return intrinsic, (1.0 if intrinsic > 0 else 0.0) * (1 if right == "CALL" else -1)
    sq = iv * math.sqrt(t)
    d1 = (math.log(spot / strike) + (r + 0.5 * iv * iv) * t) / sq
    d2 = d1 - sq
    if right == "CALL":
        return spot * _norm_cdf(d1) - strike * math.exp(-r * t) * _norm_cdf(d2), _norm_cdf(d1)
    return strike * math.exp(-r * t) * _norm_cdf(-d2) - spot * _norm_cdf(-d1), _norm_cdf(d1) - 1


def pick_expiry(underlying: str, today: date) -> date:
    """0DTE for index ETFs with daily expiries, otherwise the nearest Friday at least 1 day out."""
    if underlying.upper() in DAILY_EXPIRY_SYMBOLS:
        return today
    d = today + timedelta(days=1)
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d


def strike_step(spot: float, underlying: str) -> float:
    if underlying.upper() in DAILY_EXPIRY_SYMBOLS or spot < 25:
        return 0.5 if spot < 25 else 1.0
    return 2.5 if spot < 200 else 5.0


def quote(spot: float, strike: float, expiry: date, right: str, now: datetime, iv: float, r: float, underlying: str) -> OptionContract:
    price, delta = black_scholes(spot, strike, years_to_expiry(now, expiry), r, iv, right)
    price = max(price, 0.01)
    half_spread = max(0.01, price * 0.02)
    return OptionContract(
        underlying=underlying,
        right=right,
        strike=strike,
        expiry=expiry,
        bid=round(max(price - half_spread, 0.01), 2),
        ask=round(price + half_spread, 2),
        delta=round(delta, 4),
        iv=iv,
    )


def synthetic_chain(underlying: str, spot: float, now: datetime, iv: float, r: float, width: int = 10) -> list[OptionContract]:
    expiry = pick_expiry(underlying, now.astimezone(ET).date())
    step = strike_step(spot, underlying)
    atm = round(spot / step) * step
    strikes = [atm + i * step for i in range(-width, width + 1)]
    return [quote(spot, k, expiry, right, now, iv, r, underlying) for k in strikes for right in ("CALL", "PUT")]


def select_contract(chain: list[OptionContract], right: str, target_delta: float, max_spread_pct: float) -> OptionContract | None:
    candidates = [c for c in chain if c.right == right and c.spread_pct <= max_spread_pct and c.mid >= 0.10]
    if not candidates:
        return None
    return min(candidates, key=lambda c: abs(abs(c.delta) - target_delta))
