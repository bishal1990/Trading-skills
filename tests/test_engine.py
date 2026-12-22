from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from signal_agent.backtest import run_backtest
from signal_agent.broker.base import BUY, SELL, OrderRequest
from signal_agent.config import ET
from signal_agent.data.synthetic import SyntheticDataProvider
from signal_agent.events import EarningsCalendar
from signal_agent.indicators import add_indicators
from signal_agent.risk import initial_stop, share_count
from signal_agent.scheduler import build_scheduler
from signal_agent.universe import Company

from .conftest import breakout_bars, steady

SIGNAL = date(2026, 12, 16)
AFTER_CLOSE = datetime(2026, 12, 16, 16, 30, tzinfo=ET)
NEXT_OPEN = datetime(2026, 12, 17, 9, 35, 3, tzinfo=ET)


def next_day(frames, sym, open_, high, low, close, day="2026-12-17"):
    frames[sym] = pd.concat([frames[sym], pd.DataFrame([[open_, high, low, close, 1e6]], columns=frames[sym].columns, index=[pd.Timestamp(day)])])


def bar(open_, high, low, close):
    return pd.Series({"open": open_, "high": high, "low": low, "close": close})


def hold(engine, sym="WIN", price=100.0, qty=10, stop=95.0, now=NEXT_OPEN):
    res = engine.broker.submit_order(OrderRequest(sym, BUY, qty, price, stop=stop, ref_day="2026-12-16", ref_close=100.0), now)
    assert res.status == "FILLED"
    return engine.broker.get_positions()[-1]


def test_scan_queues_breakout_then_buys_next_session(make_engine, market):
    next_day(market, "WIN", 103.6, 104.5, 103.4, 104)
    e = make_engine(market)
    report = e.scan(AFTER_CLOSE)
    assert "WIN up to" in report and e.broker.get_positions() == []
    assert [r["symbol"] for r in e.db.pending(BUY)] == ["WIN"]

    e.monitor(NEXT_OPEN)
    (pos,) = e.broker.get_positions()
    assert pos.symbol == "WIN" and e.db.pending(BUY) == []
    assert pos.risk_per_share * pos.qty <= 25_000 * 0.0125
    assert 0.03 <= 1 - pos.stop / pos.entry_price <= 0.0801
    assert pos.checked_until == datetime(2026, 12, 17, 9, 35, tzinfo=ET)
    e.monitor(NEXT_OPEN + timedelta(minutes=5))
    assert len(e.broker.get_positions()) == 1


def test_scan_twice_gives_the_same_result(make_engine, market):
    e = make_engine(market)
    assert e.scan(AFTER_CLOSE) == e.scan(AFTER_CLOSE)
    assert len(e.db.pending(BUY)) == 1


def test_missed_scan_is_caught_up_next_morning(make_engine, market):
    next_day(market, "WIN", 103.6, 104.5, 103.4, 104)
    e = make_engine(market)
    e.monitor(NEXT_OPEN)
    assert e.db.scanned(SIGNAL) and len(e.broker.get_positions()) == 1


def test_scan_before_the_close_uses_the_previous_session(make_engine, calendar):
    e = make_engine({"SPY": steady(400, 500)})
    assert e.last_completed_session(AFTER_CLOSE.replace(hour=15)).day == date(2026, 12, 15)
    assert e.last_completed_session(AFTER_CLOSE).day == SIGNAL


def test_scan_without_data_saves_nothing(make_engine, market):
    e = make_engine(market)
    with pytest.raises(RuntimeError):
        e.scan(datetime(2026, 12, 17, 16, 30, tzinfo=ET))
    assert not e.db.scanned(date(2026, 12, 17))


def test_no_buys_in_a_market_downtrend(make_engine, market):
    market["SPY"] = steady(500, 400)
    e = make_engine(market)
    assert "new buys paused" in e.scan(AFTER_CLOSE)
    assert e.db.pending(BUY) == []


@pytest.mark.parametrize("price", [98.0, 104.5])
def test_no_buy_outside_the_buy_range(make_engine, market, price):
    e = make_engine(market)
    e.scan(AFTER_CLOSE)
    e.fill_pending(SIGNAL, {"WIN": price}, NEXT_OPEN)
    assert e.broker.get_positions() == [] and e.db.pending(BUY) == []


def test_old_buy_signals_expire(make_engine, market):
    e = make_engine(market)
    e.scan(AFTER_CLOSE)
    e.fill_pending(date(2026, 12, 17), {"WIN": 100.0}, NEXT_OPEN + timedelta(days=1))
    assert e.broker.get_positions() == [] and e.db.pending(BUY) == []


def test_one_position_per_company(make_engine, market):
    market["WINB"] = breakout_bars()
    e = make_engine(market, ciks={"WIN": "1", "WINB": "1"})
    e.scan(AFTER_CLOSE)
    assert len(e.db.pending(BUY)) == 2
    e.fill_pending(SIGNAL, {"WIN": 100.0, "WINB": 100.0}, NEXT_OPEN)
    assert len(e.broker.get_positions()) == 1


def test_stop_fills_at_the_open_on_a_gap(make_engine, market):
    e = make_engine(market)
    hold(e)
    assert not e.apply_bar("WIN", bar(90, 99, 89, 98), NEXT_OPEN)
    row = e.db.conn.execute("SELECT * FROM positions").fetchone()
    assert row["status"] == "CLOSED" and row["exit_reason"] == "stop"
    assert row["exit_price"] == pytest.approx(90, rel=0.002)


def test_winner_goes_to_breakeven_then_sells_half(make_engine, market):
    e = make_engine(market)
    pos = hold(e)
    e.apply_bar("WIN", bar(101, pos.entry_price + 2.1 * pos.risk_per_share, 101, 109), NEXT_OPEN)
    (pos,) = e.broker.get_positions()
    assert pos.stop == pos.entry_price and pos.qty == 10
    for _ in range(2):  # the half is sold only once
        e.apply_bar("WIN", bar(110, 130, 109, 125), NEXT_OPEN)
    (pos,) = e.broker.get_positions()
    assert pos.qty == 5 and pos.realized_pnl > 0
    assert not e.apply_bar("WIN", bar(110, 111, 99, 100), NEXT_OPEN)
    assert e.db.conn.execute("SELECT exit_reason FROM positions").fetchone()[0] == "breakeven_stop"
    assert e.broker.get_account_balance() > 25_000


def test_close_below_50_day_sells_next_session(make_engine, market):
    next_day(market, "LAGD", 60, 61, 59, 60, day="2026-12-17")
    next_day(market, "LAGD", 62, 63, 61, 62, day="2026-12-18")
    for sym in ("SPY", "WIN"):
        next_day(market, sym, 1, 1, 1, 1)
    e = make_engine(market)
    hold(e, "LAGD", price=103, stop=50, now=AFTER_CLOSE)
    e.scan(AFTER_CLOSE + timedelta(days=1))
    assert [r["symbol"] for r in e.db.pending(SELL)] == ["LAGD"]
    e.monitor(NEXT_OPEN + timedelta(days=1))
    assert e.broker.get_positions() == [] and e.db.pending(SELL) == []


def test_split_restates_the_position(make_engine, market):
    e = make_engine(market)
    halved = market["WIN"].copy()
    halved[["open", "high", "low", "close"]] /= 2
    e.provider._frames["WIN"] = halved  # data now adjusted for a 2-for-1 split
    pos = hold(e)
    e.db.conn.execute("UPDATE positions SET ref_close=103.5")
    before = e.equity()
    e.reconcile_splits(NEXT_OPEN)
    e.reconcile_splits(NEXT_OPEN)
    (after,) = e.broker.get_positions()
    assert after.qty == 20 and after.stop == pytest.approx(pos.stop / 2)
    assert e.equity() == pytest.approx(before)


def test_after_hours_prices_never_hit_a_stop(make_engine, market, monkeypatch):
    e = make_engine(market)
    hold(e, now=datetime(2026, 12, 17, 9, 30, tzinfo=ET))
    idx = pd.DatetimeIndex([datetime(2026, 12, 17, 10, 0, tzinfo=ET), datetime(2026, 12, 17, 17, 0, tzinfo=ET)])
    df = pd.DataFrame({"open": [100, 50], "high": [101, 51], "low": [99, 49], "close": [100, 50], "volume": [1, 1]}, index=idx)
    monkeypatch.setattr(e.provider, "get_intraday", lambda *a: {"WIN": df})
    e.update_positions(datetime(2026, 12, 17, 18, 0, tzinfo=ET))
    assert len(e.broker.get_positions()) == 1


def test_holiday_is_idle(make_engine, market):
    e = make_engine(market)
    e.monitor(datetime(2026, 12, 25, 10, 0, 3, tzinfo=ET))
    assert not e.notifier.sent


def test_broker_rejects_bad_orders(make_engine, market):
    b = make_engine(market).broker
    reject = lambda **kw: b.submit_order(OrderRequest(**{"symbol": "A", "side": BUY, "qty": 1, "price": 10.0, "stop": 9.0} | kw), NEXT_OPEN).status == "REJECTED"
    assert reject(stop=None) and reject(stop=11.0) and reject(qty=0) and reject(qty=10_000) and reject(side=SELL)
    assert not reject()
    assert reject()  # already open


def test_stop_and_size(settings):
    assert initial_stop(100, 95, settings) == 94.9 or initial_stop(100, 95, settings) == 94.91
    assert initial_stop(100, 80, settings) == 92.0  # never wider than 8%
    assert initial_stop(100, 99, settings) == 97.0  # never tighter than 3%
    assert share_count(100, 92, 25_000, 25_000, settings) == 39  # risk $312.50 at $8 a share
    assert share_count(100, 97, 25_000, 25_000, settings) == 62  # capped at 25% of equity
    assert share_count(100, 92, 25_000, 1_000, settings) == 10  # capped by cash


def test_scheduler_jobs(make_engine, market):
    assert {j.id for j in build_scheduler(make_engine(market)).get_jobs()} == {"monitor_open", "monitor", "scan"}


def test_earnings_file(tmp_path):
    p = tmp_path / "e.yaml"
    p.write_text("earnings:\n  NVDA: ['2026-12-20']\n")
    cal = EarningsCalendar.load(p)
    assert cal.reports_soon("NVDA", SIGNAL, 5) and not cal.reports_soon("NVDA", SIGNAL, 3)
    assert not cal.reports_soon("AAPL", SIGNAL, 5)
    p.write_text("earnings:\n")
    assert EarningsCalendar.load(p).earnings == {}


def test_backtest_matches_live_rules(settings, market, calendar):
    next_day(market, "WIN", 103, 103.4, 90, 91)  # bought at the open, stopped out the same day
    next_day(market, "SPY", 500, 501, 499, 500)
    universe = {s: Company(s, s, s) for s in market if s != "SPY"}
    r = run_backtest(settings, SyntheticDataProvider(frames=market), universe, date(2026, 12, 10), date(2026, 12, 17), calendar)
    assert r.closed == 1 and r.trades[0]["exit_reason"] == "stop"
    assert -0.0126 < r.total_return < -0.005
