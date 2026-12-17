"""The trading engine: pre-market prep, 5-minute scans, exits, flatten and journal."""
from __future__ import annotations

import json
import logging
import math
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from .broker.base import BUY_TO_OPEN, SELL_TO_CLOSE, BrokerClient, OrderRequest
from .config import ET, Settings
from .data.base import MarketDataProvider, completed_bars, regular_session
from .db import Database
from .events import EventCalendar
from .indicators import add_indicators
from .levels import KeyLevels, opening_range, premarket_levels, previous_day_levels
from .market_calendar import MarketCalendar, Session
from .notifier import Notifier
from .options import quote, select_contract
from .strategy import CALL, evaluate

log = logging.getLogger(__name__)
MULT = 100


class Engine:
    def __init__(
        self,
        settings: Settings,
        provider: MarketDataProvider,
        broker: BrokerClient,
        db: Database,
        notifier: Notifier,
        calendar: MarketCalendar | None = None,
    ):
        self.s = settings
        self.provider = provider
        self.broker = broker
        self.db = db
        self.notifier = notifier
        self.calendar = calendar or MarketCalendar()
        self.events = EventCalendar.load(settings.events_path)
        self._levels: dict[str, KeyLevels] = {}
        self._levels_day: date | None = None

    # ------------------------------------------------------------------ helpers
    @property
    def symbols(self) -> list[str]:
        return list(dict.fromkeys([*self.s.benchmarks, *self.s.watchlist]))

    def _session(self, now: datetime) -> Session | None:
        return self.calendar.session(now.astimezone(ET).date())

    def _levels_for(self, day: date) -> dict[str, KeyLevels]:
        if self._levels_day != day:
            self._levels = {sym: KeyLevels(**data) for sym, data in self.db.load_levels(day).items()}
            self._levels_day = day
        return self._levels

    def _save_levels(self, day: date) -> None:
        for sym, lv in self._levels.items():
            self.db.save_levels(day, sym, lv.as_dict())

    def _fetch(self, now: datetime, session: Session, include_extended: bool = False) -> dict[str, pd.DataFrame]:
        prev = self.calendar.previous_session(session.day)
        start = prev.open if prev else session.open - timedelta(days=1)
        raw = self.provider.get_bars(self.symbols, start - timedelta(hours=6), now)
        out = {}
        for sym, df in raw.items():
            df = completed_bars(df, now)
            if not include_extended:
                parts = [regular_session(df, session.open, session.close)]
                if prev:
                    parts.insert(0, regular_session(df, prev.open, prev.close))
                df = pd.concat(parts)
            out[sym] = df
        return out

    def flatten_time(self, session: Session) -> datetime:
        """15:50 ET normally; 10 minutes before the bell on early-close days."""
        regular = datetime.combine(session.day, self.s.flatten_time, tzinfo=ET)
        return min(regular, session.close - timedelta(minutes=10))

    # ------------------------------------------------------------------ jobs
    def premarket(self, now: datetime) -> None:
        session = self._session(now)
        if session is None:
            log.info("Market closed today; skipping pre-market job")
            return
        self.events = EventCalendar.load(self.s.events_path)
        prev = self.calendar.previous_session(session.day)
        bars = self._fetch(now, session, include_extended=True)
        levels = self._levels_for(session.day)
        for sym in self.symbols:
            df = bars.get(sym, pd.DataFrame())
            lv = levels.setdefault(sym, KeyLevels())
            if prev is not None:
                lv.pdh, lv.pdl = previous_day_levels(df, prev.open, prev.close)
            lv.pmh, lv.pml = premarket_levels(df, session.open)
        self._save_levels(session.day)
        blackout = [s for s in self.symbols if self.events.has_earnings(s, now, self.s.earnings_lookahead_hours)]
        macro_today = [f"{e.name} @ {e.at:%H:%M}" for e in self.events.macro if e.at.date() == session.day]
        msg = [f"Pre-market {session.day} ({'early close ' + session.close.strftime('%H:%M') if session.is_early_close else 'full day'})"]
        if macro_today:
            msg.append("Macro: " + ", ".join(macro_today))
        if blackout:
            msg.append("Earnings blackout: " + ", ".join(blackout))
        log.info(" | ".join(msg))

    def cache_opening_range(self, now: datetime) -> None:
        session = self._session(now)
        if session is None:
            return
        bars = self._fetch(now, session)
        levels = self._levels_for(session.day)
        for sym in self.symbols:
            lv = levels.setdefault(sym, KeyLevels())
            lv.orh, lv.orl = opening_range(bars.get(sym, pd.DataFrame()), session.open, self.s.opening_buffer_mins)
        self._save_levels(session.day)
        log.info("Opening range cached for %d symbols", len(levels))

    def scan(self, now: datetime) -> list:
        session = self._session(now)
        if session is None or not (session.open < now <= session.close):
            return []
        bars = self._fetch(now, session)
        frames = {sym: add_indicators(df, self.s) if len(df) else None for sym, df in bars.items()}
        self.manage_exits(now, session, frames)
        if now >= self.flatten_time(session):
            self.flatten(now)

        levels = self._levels_for(session.day)
        bench = {b: frames.get(b) for b in self.s.benchmarks}
        evaluations = []
        for sym in self.s.watchlist:
            ev = evaluate(
                sym,
                frames.get(sym),
                now=now,
                session_open=session.open,
                session_close=session.close,
                benchmarks=bench,
                levels=levels.get(sym, KeyLevels()),
                events=self.events,
                s=self.s,
                halted=self.provider.is_halted(sym),
            )
            self.db.log_evaluation(now, ev)
            evaluations.append(ev)
            if ev.passed:
                self._enter(ev, now)
        passed = [e.symbol + ":" + e.direction for e in evaluations if e.passed]
        log.info("Scan %s: %d evaluated, signals=%s", now.strftime("%H:%M"), len(evaluations), passed or "none")
        return evaluations

    def flatten(self, now: datetime, reason: str = "eod_flatten") -> int:
        positions = self.broker.get_positions()
        if not positions:
            return 0
        session = self._session(now)
        frames = {}
        if session is not None:
            frames = {s: df for s, df in self._fetch(now, session).items() if len(df)}
        for pos in positions:
            df = frames.get(pos.underlying)
            spot = float(df["close"].iloc[-1]) if df is not None else pos.entry_underlying
            self._exit(pos, spot, now, reason)
        return len(positions)

    def journal(self, now: datetime) -> str:
        day = now.astimezone(ET).date()
        body = build_journal(self.db, day)
        self.db.save_journal(day, now, body)
        out = Path(self.s.db_path).parent / "journal" / f"{day}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body)
        self.notifier.send(body)
        return body

    # ------------------------------------------------------------------ trading
    def _risk_blocked(self, now: datetime, symbol: str) -> str | None:
        positions = self.broker.get_positions()
        if len(positions) >= self.s.max_open_positions:
            return "max_open_positions"
        if any(p.underlying == symbol for p in positions):
            return "already_in_symbol"
        realized = getattr(self.broker, "realized_pnl", lambda d: 0.0)(now.astimezone(ET).date())
        if realized <= -self.s.max_daily_loss_pct * self.s.account_size:
            return "daily_loss_limit"
        return None

    def _enter(self, ev, now: datetime) -> None:
        blocked = self._risk_blocked(now, ev.symbol)
        if blocked:
            log.info("Signal %s %s not taken: %s", ev.symbol, ev.direction, blocked)
            return
        spot = ev.metrics["close"]
        chain = self.broker.get_option_chain(ev.symbol, spot, now)
        contract = select_contract(chain, ev.direction, self.s.target_delta, self.s.max_spread_pct)
        if contract is None:
            log.info("No suitable %s contract for %s", ev.direction, ev.symbol)
            return
        risk_per_contract = contract.ask * self.s.stop_loss_pct * MULT
        budget = self.s.account_size * self.s.risk_per_trade_pct
        qty = max(1, min(self.s.max_contracts, math.floor(budget / risk_per_contract))) if risk_per_contract > 0 else 1
        res = self.broker.submit_order(OrderRequest(contract, BUY_TO_OPEN, qty, spot, reason="signal"), now)
        if res.status != "FILLED":
            log.warning("Entry rejected for %s: %s", contract.symbol, res.message)
            return
        m = ev.metrics
        self.notifier.send(
            f"[{self.s.trading_mode.upper()}] {ev.direction} {ev.symbol} @ {spot:.2f}\n"
            f"Bought {qty}x {contract.symbol} @ {res.fill_price:.2f} (delta {contract.delta:+.2f}"
            f"{', synthetic quote' if contract.synthetic else ''})\n"
            f"VWAP {m['vwap']:.2f} | RVOL {m['rvol']:.1f}x | RSI {m['rsi']:.0f} | ATR {m['atr']:.2f}\n"
            f"Stop -{self.s.stop_loss_pct:.0%} / Target +{self.s.take_profit_pct:.0%}"
        )

    def _mark(self, pos, spot: float, now: datetime):
        expiry = date.fromisoformat(pos.expiry)
        return quote(spot, pos.strike, expiry, pos.right, now, pos.iv, self.s.risk_free_rate, pos.underlying)

    def manage_exits(self, now: datetime, session: Session, frames: dict[str, pd.DataFrame | None]) -> None:
        for pos in self.broker.get_positions():
            df = frames.get(pos.underlying)
            if df is None or df.empty:
                continue
            last = df.iloc[-1]
            spot = float(last["close"])
            mid = self._mark(pos, spot, now).mid
            reason = None
            if mid <= pos.entry_price * (1 - self.s.stop_loss_pct):
                reason = "stop_loss"
            elif mid >= pos.entry_price * (1 + self.s.take_profit_pct):
                reason = "take_profit"
            elif pd.notna(last.get("vwap")) and ((pos.right == CALL and spot < last["vwap"]) or (pos.right != CALL and spot > last["vwap"])):
                reason = "vwap_lost"
            if reason:
                self._exit(pos, spot, now, reason)

    def _exit(self, pos, spot: float, now: datetime, reason: str) -> None:
        contract = self._mark(pos, spot, now)
        res = self.broker.submit_order(OrderRequest(contract, SELL_TO_CLOSE, pos.qty, spot, reason=reason), now)
        if res.status == "FILLED":
            pnl = (res.fill_price - pos.entry_price) * pos.qty * MULT
            self.notifier.send(
                f"[{self.s.trading_mode.upper()}] EXIT {pos.contract} x{pos.qty} @ {res.fill_price:.2f} ({reason})\n"
                f"Entry {pos.entry_price:.2f} -> P&L {pnl:+,.2f}"
            )


def build_journal(db: Database, day: date) -> str:
    evals = db.evaluations_for_day(day)
    trades = db.conn.execute(
        "SELECT * FROM positions WHERE substr(entry_time,1,10)=? ORDER BY id", (day.isoformat(),)
    ).fetchall()
    fails = Counter()
    for e in evals:
        for r in json.loads(e["reasons"] or "[]"):
            fails[r.split(":")[0]] += 1
    signals = [e for e in evals if e["passed"]]
    closed = [t for t in trades if t["status"] == "CLOSED"]
    wins = [t for t in closed if (t["pnl"] or 0) > 0]
    total = sum(t["pnl"] or 0 for t in closed)

    lines = [f"Daily journal {day}", ""]
    lines.append(f"Evaluations: {len(evals)} | Signals: {len(signals)} | Trades: {len(trades)}")
    if closed:
        lines.append(f"Closed: {len(closed)} | Win rate: {len(wins) / len(closed):.0%} | Net P&L: {total:+,.2f}")
    lines.append("")
    if trades:
        lines.append("Trades:")
        for t in trades:
            pnl = f"{t['pnl']:+,.2f}" if t["pnl"] is not None else "open"
            exit_ = f"{t['exit_price']:.2f} ({t['exit_reason']})" if t["exit_price"] is not None else "-"
            lines.append(f"- {t['entry_time'][11:16]} {t['contract']} x{t['qty']} in {t['entry_price']:.2f} out {exit_} P&L {pnl}")
        lines.append("")
    if fails:
        lines.append("Top filters that blocked setups:")
        for reason, n in fails.most_common(6):
            lines.append(f"- {reason}: {n}")
    return "\n".join(lines)
