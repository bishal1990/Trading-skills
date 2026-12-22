"""Stop placement and position sizing."""
from __future__ import annotations

import math


def initial_stop(entry: float, base_low: float, s) -> float:
    """Just under the final contraction's low, kept between the minimum and maximum stop distance."""
    return round(min(max(base_low * 0.999, entry * (1 - s.max_stop_pct)), entry * (1 - s.min_stop_pct)), 2)


def share_count(entry: float, stop: float, equity: float, cash: float, s) -> int:
    """Shares that lose RISK_PER_TRADE_PCT of equity at the stop, capped by position size and cash."""
    if entry <= stop:
        return 0
    return max(
        0,
        math.floor(
            min(equity * s.risk_per_trade_pct / (entry - stop), equity * s.max_position_pct / entry, cash / entry)
        ),
    )
