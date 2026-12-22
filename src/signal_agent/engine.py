"""The trading engine.

After each close `scan` judges all S&P 500 companies and queues orders. During the next session
`monitor` fills queued orders and manages open positions on completed 5-minute bars. The backtest
drives the same methods with one daily bar at a time.
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import date, datetime, timedelta

import pandas as pd

from .broker.base import BUY as BUY_ORDER
from .broker.base import SELL, BrokerClient, OrderRequest, Position
from .config import ET, Settings
from .data.base import MarketDataProvider, completed_bars
from .db import Database
from .events import EarningsCalendar
from .indicators import add_indicators, rs_ratings
from .market_calendar import MarketCalendar, Session
from .notifier import Notifier
from .risk import initial_stop, share_count
from .strategy import BUY, SETUP, evaluate, market_uptrend
from .universe import Company

log = logging.getLogger(__name__)

HISTORY_DAYS = 460  # calendar days: 253 sessions for relative strength, with room to spare
SETTLE = timedelta(minutes=20)  # daily bars are final, and free to query, this long after the close


class Engine:
    def __init__(
        self,
        settings: Settings,
        provider: MarketDataProvider,
        broker: BrokerClient,
        db: Database,
        notifier: Notifier,
        universe: dict[str, Company],
        calendar: MarketCalendar | None = None,
    ):
        self.s = settings
        self.provider = provider
        self.broker = broker
        self.db = db
        self.notifier = notifier
        self.universe = universe
        self.calendar = calendar or MarketCalendar()

    # ------------------------------------------------------------------ helpers
    def last_completed_session(self, now: datetime) -> Session:
        day = now.astimezone(ET).date()
        session = self.calendar.session(day)
        if session is not None and now >= session.close + SETTLE:
            return session
        return self.calendar.previous_session(day)

    def equity(self) -> float:
        return self.broker.get_account_balance() + sum(p.qty * p.last_price for p in self.broker.get_positions())

    def _company(self, symbol: str) -> str:
        c = self.universe.get(symbol)
        return c.cik if c else symbol

    def _alert(self, text: str) -> None:
        self.notifier.send(f"[{self.s.trading_mode.upper()}] {text}")

    # ------------------------------------------------------------------ after the close
    def scan(self, now: datetime) -> str:
        """Judge every company at the last completed close, queue orders and send the report."""
        self.reconcile_splits(now)
        self.update_positions(now)
        day = self.last_completed_session(now).day
        held = [p.symbol for p in self.broker.get_positions()]
        symbols = list(dict.fromkeys([self.s.benchmark, *self.universe, *held]))
        daily = self.provider.get_daily(symbols, day - timedelta(days=HISTORY_DAYS), day)
        frames = {sym: add_indicators(df) for sym, df in daily.items() if len(df)}
        evaluations = self.scan_day(day, frames)
        if not any(e.reasons != ["missing_or_stale_bar"] for e in evaluations):
            raise RuntimeError(f"No daily bars for {day}; nothing was saved")
        body = build_report(self, day, evaluations, market_uptrend(frames.get(self.s.benchmark), day))
        self.db.save_report(day, body)
        self.notifier.send(body)
        return body

    def scan_day(self, day: date, frames: dict[str, pd.DataFrame]) -> list:
        """`frames` hold indicators and may extend past `day`; later bars are never read."""
        ts = pd.Timestamp(day)
        earnings = EarningsCalendar.load(self.s.events_path)
        scores = {sym: frames[sym].at[ts, "rs_score"] for sym in self.universe if sym in frames and ts in frames[sym].index}
        ratings = rs_ratings(scores)
        evaluations = [
            evaluate(sym, frames.get(sym), day, ratings.get(sym), self.s, earnings.reports_soon(sym, day, self.s.earnings_buffer_days))
            for sym in self.universe
        ]
        pending = []
        for pos in self.broker.get_positions():
            df = frames.get(pos.symbol)
            if df is not None and ts in df.index and df.at[ts, "close"] < df.at[ts, "sma50"]:
                pending.append({"symbol": pos.symbol, "side": SELL, "reason": "closed_below_50_day"})
        if not self.s.require_market_uptrend or market_uptrend(frames.get(self.s.benchmark), day):
            buys = sorted((e for e in evaluations if e.status == BUY), key=lambda e: -e.metrics["rs"])
            pending += [
                {"symbol": e.symbol, "side": BUY_ORDER, "rank": n, "pivot": e.base.pivot, "base_low": e.base.low, "close": e.metrics["close"], "reason": "vcp_breakout"}
                for n, e in enumerate(buys)
            ]
        if any(e.reasons != ["missing_or_stale_bar"] for e in evaluations):
            self.db.save_scan(day, evaluations, pending)
        return evaluations

    # ------------------------------------------------------------------ during the session
    def monitor(self, now: datetime) -> None:
        """Runs every 5 minutes while the market is open."""
        session = self.calendar.session(now.astimezone(ET).date())
        if session is None or not session.open < now < session.close:
            return
        # Stops come first, so a failed catch-up scan can't hold them up.
        self.reconcile_splits(now)
        self.update_positions(now)
        previous = self.calendar.previous_session(session.day)
        if not self.db.scanned(previous.day):  # the machine was off at the last close
            log.info("No scan saved for %s; running it now", previous.day)
            self.scan(now)
        symbols = {r["symbol"] for side in (BUY_ORDER, SELL) for r in self.db.pending(side)}
        if symbols:
            bars = self._regular_bars(sorted(symbols), session.open, now)
            prices = {sym: float(df["close"].iloc[-1]) for sym, df in bars.items() if len(df)}
            self.fill_pending(previous.day, prices, _floor(now))

    def fill_pending(self, signal_day: date, prices: dict[str, float], now: datetime) -> None:
        """Execute orders queued by the scan of `signal_day`. Symbols without a price wait."""
        for row in self.db.pending(SELL):
            pos = next((p for p in self.broker.get_positions() if p.symbol == row["symbol"]), None)
            if pos is None:
                self.db.drop_pending(row["symbol"], SELL)
            elif row["symbol"] in prices:
                self._sell(pos, pos.qty, prices[pos.symbol], now, row["reason"])
        for row in self.db.pending(BUY_ORDER):
            if row["day"] != signal_day.isoformat():
                self.db.drop_pending(row["symbol"], BUY_ORDER)
            elif row["symbol"] in prices:
                why = self._buy(row, prices[row["symbol"]], now)
                if why:
                    log.info("Buy of %s skipped: %s", row["symbol"], why)
                self.db.drop_pending(row["symbol"], BUY_ORDER)

    def _buy(self, row, price: float, now: datetime) -> str | None:
        """Buy, or return the reason for not buying."""
        sym, positions = row["symbol"], self.broker.get_positions()
        if price < row["pivot"]:
            return "fell back below the pivot"
        if price > row["pivot"] * (1 + self.s.max_chase_pct):
            return "too far above the pivot"
        if len(positions) >= self.s.max_open_positions:
            return "already at the position limit"
        if self._company(sym) in {self._company(p.symbol) for p in positions}:
            return "company already held"
        entry = price * (1 + self.s.slippage_pct)
        stop = initial_stop(entry, row["base_low"], self.s)
        # A cent of headroom, because the fill price is rounded to the cent.
        qty = share_count(entry + 0.01, stop, self.equity(), self.broker.get_account_balance(), self.s)
        if qty < 1:
            return "not enough cash for one share"
        order = OrderRequest(sym, BUY_ORDER, qty, price, stop=stop, reason=row["reason"], ref_day=row["day"], ref_close=row["close"])
        res = self.broker.submit_order(order, now)
        if res.status != "FILLED":
            return res.message or res.status
        self._alert(
            f"BUY {sym} x{qty} @ {res.fill_price:.2f}\n"
            f"Pivot {row['pivot']:.2f} | Stop {stop:.2f} ({stop / res.fill_price - 1:.1%}) | Risk ${(res.fill_price - stop) * qty:,.0f}"
        )
        return None

    def update_positions(self, now: datetime) -> None:
        """Apply every completed regular-hours bar that open positions have not seen yet."""
        positions = self.broker.get_positions()
        if not positions:
            return
        bars = self._regular_bars([p.symbol for p in positions], min(p.checked_until for p in positions), now)
        for pos in positions:
            df = bars.get(pos.symbol)
            if df is None:
                continue
            for start, bar in df[df.index >= pd.Timestamp(pos.checked_until)].iterrows():
                if not self.apply_bar(pos.symbol, bar, (start + pd.Timedelta(minutes=5)).to_pydatetime()):
                    break

    def apply_bar(self, symbol: str, bar, end: datetime) -> bool:
        """Manage one position on one completed bar. Returns False once it is closed.

        The stop is checked first: when a bar touches both the stop and a target, assume the worse.
        """
        pos = next((p for p in self.broker.get_positions() if p.symbol == symbol), None)
        if pos is None:
            return False
        if bar["low"] <= pos.stop:
            reason = "stop" if pos.stop < pos.entry_price else "breakeven_stop"
            self._sell(pos, pos.qty, min(float(bar["open"]), pos.stop), end, reason)
            return False
        if bar["high"] >= pos.entry_price + self.s.breakeven_r * pos.risk_per_share and pos.stop < pos.entry_price:
            self.broker.update_stop(symbol, pos.entry_price)
        target = pos.entry_price + self.s.partial_r * pos.risk_per_share
        if bar["high"] >= target and pos.qty == pos.initial_qty and pos.qty > 1:
            self._sell(pos, pos.qty // 2, max(float(bar["open"]), target), end, "partial_profit")
        self.db.mark(pos.id, float(bar["close"]), end)
        return True

    def _sell(self, pos: Position, qty: int, price: float, now: datetime, reason: str) -> None:
        res = self.broker.submit_order(OrderRequest(pos.symbol, SELL, qty, price, reason=reason), now)
        if res.status != "FILLED":
            log.error("Sell of %s x%d was not filled: %s", pos.symbol, qty, res.message or res.status)
            return
        if qty == pos.qty:
            self.db.drop_pending(pos.symbol, SELL)
        pnl = (res.fill_price - pos.entry_price) * qty
        self._alert(f"SELL {pos.symbol} x{qty} @ {res.fill_price:.2f} ({reason.replace('_', ' ')})\nEntry {pos.entry_price:.2f} | P&L {pnl:+,.2f}")

    # ------------------------------------------------------------------ data upkeep
    def _regular_bars(self, symbols: list[str], start: datetime, now: datetime) -> dict[str, pd.DataFrame]:
        out = {}
        sessions: dict[date, Session | None] = {}
        for sym, df in self.provider.get_intraday(symbols, start, now).items():
            df = completed_bars(df, now)
            keep = []
            for ts in df.index:
                if ts.date() not in sessions:
                    sessions[ts.date()] = self.calendar.session(ts.date())
                ses = sessions[ts.date()]
                keep.append(ses is not None and ses.open <= ts < ses.close)
            out[sym] = df[pd.array(keep, dtype=bool)] if len(df) else df
        return out

    def reconcile_splits(self, now: datetime) -> None:
        """Prices are split-adjusted, so a past close that changed means the stock has split."""
        today = now.astimezone(ET).date()
        if self.db.get_meta("splits_checked") == today.isoformat():
            return
        for pos in self.broker.get_positions():
            ref = date.fromisoformat(pos.ref_day)
            df = self.provider.get_daily([pos.symbol], ref, ref).get(pos.symbol)
            if df is None or df.empty:
                continue
            ratio = pos.ref_close / float(df["close"].iloc[-1])
            if abs(ratio - 1) > 0.02:
                self.db.apply_split(pos.id, ratio, float(df["close"].iloc[-1]))
                self._alert(f"{pos.symbol} split: position restated at {ratio:.4g} shares for 1")
        self.db.set_meta("splits_checked", today.isoformat())


def _floor(now: datetime) -> datetime:
    """Start of the current 5-minute bar, so that bar is applied to a new position once it completes."""
    return now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)


def build_report(engine: Engine, day: date, evaluations: list, uptrend: bool) -> str:
    db, s = engine.db, engine.s
    positions = engine.broker.get_positions()
    lines = [f"Minervini report {day}", f"Market ({s.benchmark}): " + ("uptrend" if uptrend else "not in an uptrend" + (", new buys paused" if s.require_market_uptrend else ""))]
    counts = Counter(e.status for e in evaluations)
    in_trend = sum(counts[k] for k in ("BUY", "SETUP", "TREND"))
    lines.append(f"Scanned {len(evaluations)} | Trend template {in_trend} | Setups {counts[SETUP]} | Breakouts {counts[BUY]}")
    missing = sum(e.reasons == ["missing_or_stale_bar"] for e in evaluations)
    if missing:
        lines.append(f"No current price data for {missing}")

    queued = db.pending(BUY_ORDER)
    if queued:
        lines += ["", "Buying next session if still in range:"]
        lines += [f"- {r['symbol']} up to {r['pivot'] * (1 + s.max_chase_pct):.2f} (pivot {r['pivot']:.2f})" for r in queued]
    leaving = db.pending(SELL)
    if leaving:
        lines += ["", "Selling next session: " + ", ".join(f"{r['symbol']} ({r['reason'].replace('_', ' ')})" for r in leaving)]

    setups = sorted((e for e in evaluations if e.status == SETUP), key=lambda e: e.base.pivot / e.metrics["close"])[:10]
    if setups:
        lines += ["", "Closest to a breakout:"]
        for e in setups:
            depths = " > ".join(f"{d:.0%}" for d in e.base.depths)
            lines.append(f"- {e.symbol} {e.metrics['close']:.2f}, pivot {e.base.pivot:.2f} | RS {e.metrics['rs']} | pullbacks {depths}")

    trades = db.conn.execute("SELECT * FROM orders WHERE status='FILLED' AND substr(created_at,1,10)=? ORDER BY id", (day.isoformat(),)).fetchall()
    if trades:
        lines += ["", "Trades:"] + [f"- {t['side']} {t['symbol']} x{t['qty']} @ {t['price']:.2f} ({t['note'].replace('_', ' ')})" for t in trades]
    if positions:
        lines += ["", "Open positions:"]
        lines += [f"- {p.symbol} x{p.qty} {p.last_price / p.entry_price - 1:+.1%} | stop {p.stop:.2f}" for p in positions]
    lines += ["", f"Equity ${engine.equity():,.2f}"]
    return "\n".join(lines)

