from dataclasses import replace
from datetime import date

import numpy as np
import pandas as pd
import pytest

from signal_agent.indicators import add_indicators, rs_ratings
from signal_agent.strategy import BUY, NONE, SETUP, TREND, evaluate, find_base, find_contractions, market_uptrend, trend_template

from .conftest import breakout_bars, steady

DAY = date(2026, 12, 16)


def judge(bars, s, day=DAY, rs=90, **kw):
    return evaluate("X", add_indicators(bars), day, rs, s, **kw)


def test_breakout_from_vcp_is_a_buy(settings):
    ev = judge(breakout_bars(), settings)
    assert ev.status == BUY, ev.reasons
    assert len(ev.base.depths) == 3
    assert list(ev.base.depths) == sorted(ev.base.depths, reverse=True)
    assert ev.base.pivot == pytest.approx(98.5 * 1.002)  # high of the last pullback, not of the base
    assert ev.base.low == pytest.approx(95 * 0.998)


def test_day_before_breakout_is_a_setup(settings):
    assert judge(breakout_bars(), settings, day=date(2026, 12, 15)).status == SETUP


@pytest.mark.parametrize(
    "bars, kw, reason",
    [
        (breakout_bars(breakout_volume=6e5), {}, "breakout_volume_too_low"),
        (breakout_bars(breakout_close=108), {}, "extended_past_pivot"),
        (breakout_bars(), {"earnings_soon": True}, "earnings_soon"),
    ],
)
def test_breakout_filters(settings, bars, kw, reason):
    ev = judge(bars, settings, **kw)
    assert ev.status == TREND and ev.reasons == [reason]


def test_future_bars_never_change_a_verdict(settings):
    full = add_indicators(breakout_bars())
    for n in (280, 320, 340, len(full) - 1):
        day = full.index[n].date()
        assert evaluate("X", full, day, 90, settings) == evaluate("X", add_indicators(breakout_bars().iloc[: n + 1]), day, 90, settings)


GOOD = {"close": 100, "sma50": 90, "sma150": 80, "sma200": 70, "sma200_month_ago": 69, "high_52w": 110, "low_52w": 60}


@pytest.mark.parametrize(
    "change, rs, failed",
    [
        ({}, 70, []),
        ({"close": 75, "sma50": 74, "sma150": 76}, 70, ["above_150_200_sma", "sma50_above_150_200", "within_25pct_of_52w_high", "30pct_above_52w_low"]),
        ({"sma150": 69}, 70, ["sma150_above_sma200"]),
        ({"sma200_month_ago": 71}, 70, ["sma200_rising_1_month"]),
        ({"sma50": 79}, 70, ["sma50_above_150_200"]),
        ({"sma50": 101}, 70, ["above_sma50"]),
        ({"low_52w": 80}, 70, ["30pct_above_52w_low"]),
        ({"high_52w": 140}, 70, ["within_25pct_of_52w_high"]),
        ({}, 69, ["rs_rating"]),
        ({}, None, ["rs_rating"]),
    ],
)
def test_each_trend_template_rule(settings, change, rs, failed):
    assert set(trend_template(pd.Series(GOOD | change), rs, settings)) == set(failed)


def test_find_contractions():
    high = np.array([100.0, 95, 90, 97, 92, 94])
    low = np.array([99.0, 90, 80, 93, 90, 93])
    assert [(i, j) for i, j, _ in find_contractions(high, low, 0.02)] == [(0, 2), (3, 4)]


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"min_contractions": 4}, "too_few_contractions"),
        ({"max_contractions": 2}, "too_many_contractions"),
        ({"base_min_days": 100}, "base_too_short"),
        ({"max_base_depth_pct": 0.10}, "base_too_deep"),
        ({"max_final_contraction_pct": 0.02}, "not_tight_enough"),
        ({"tightening_ratio": 0.1}, "not_tight_enough"),
    ],
)
def test_base_rules(settings, change, reason):
    df = breakout_bars()
    assert find_base(df, len(df) - 1, replace(settings, **change)) == (None, reason)


def test_base_needs_volume_to_dry_up(settings):
    df = breakout_bars()
    df["volume"] = 1e6
    assert find_base(df, len(df) - 1, settings) == (None, "volume_not_drying_up")


def test_bad_data_is_skipped(settings):
    assert judge(breakout_bars(), settings, day=date(2026, 12, 17)).reasons == ["missing_or_stale_bar"]
    assert evaluate("X", None, DAY, 90, settings).reasons == ["missing_or_stale_bar"]
    assert judge(breakout_bars(breakout_volume=0), settings).reasons == ["zero_volume"]
    young = judge(breakout_bars().iloc[-200:], settings)
    assert young.status == NONE and young.reasons == ["under_1_year_of_history"]


def test_rs_rating_spans_1_to_99():
    r = rs_ratings({"A": 0.1, "B": 0.5, "C": 0.9, "D": float("nan")})
    assert r == {"A": 1, "B": 50, "C": 99}


def test_market_uptrend():
    assert market_uptrend(add_indicators(steady(400, 500)), DAY)
    assert not market_uptrend(add_indicators(steady(500, 400)), DAY)
    assert not market_uptrend(None, DAY)
