"""Run the live rules over past daily bars, starting from an empty paper account.

Limits: it uses today's S&P 500 members, so companies that were dropped are missing and results
look better than they would have been. Intraday order within a day is unknown, so a day that
touches both the stop and a target counts as a stop.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta

import pandas as pd

from .broker import PaperBrokerClient
from .data.base import MarketDataProvider
from .db import Database
from .engine import HISTORY_DAYS, Engine
from .indicators import add_indicators
from .market_calendar import MarketCalendar
from .notifier import Notifier
from .universe import Company


class _Silent(Notifier):
    def send(self, text: str) -> bool:
        return True


@dataclass(frozen=True)
class BacktestResult:
    start: date
    end: date
    total_return: float
    benchmark_return: float
    max_drawdown: float
    closed: int
    still_open: int
    win_rate: float
    avg_win: float
    avg_loss: float
    trades: list[dict]

    def summary(self) -> str:
        return "\n".join(
            [
                f"Backtest {self.start} to {self.end}",
                f"Return {self.total_return:+.1%} (SPY {self.benchmark_return:+.1%}) | Max drawdown {self.max_drawdown:.1%}",
                f"Closed trades {self.closed} | Win rate {self.win_rate:.0%} | Average win {self.avg_win:+.1%}, loss {self.avg_loss:+.1%} | Still open {self.still_open}",
                "Uses today's S&P 500 members, so past results are flattered.",
            ]
        )


def run_backtest(settings, provider: MarketDataProvider, universe: dict[str, Company], start: date, end: date, calendar: MarketCalendar | None = None) -> BacktestResult:
    calendar = calendar or MarketCalendar()
    s = replace(settings, trading_mode="paper")
    db = Database(":memory:", s.account_size)
    engine = Engine(s, provider, PaperBrokerClient(db, s), db, _Silent(), universe, calendar)
    daily = provider.get_daily([s.benchmark, *universe], start - timedelta(days=HISTORY_DAYS), end)
    frames = {sym: add_indicators(df) for sym, df in daily.items() if len(df)}
    if s.benchmark not in frames:
        raise SystemExit(f"No price data for {s.benchmark}")

    sessions = calendar.sessions(start, end)
    curve, previous, last = [s.account_size], None, None
    for ses in sessions:
        ts = pd.Timestamp(ses.day)
        if ts not in frames[s.benchmark].index:
            continue  # not published yet
        if previous is not None:
            wanted = {r["symbol"] for side in ("BUY", "SELL") for r in db.pending(side)}
            opens = {sym: float(frames[sym].at[ts, "open"]) for sym in wanted if sym in frames and ts in frames[sym].index}
            engine.fill_pending(previous, opens, ses.open)
        for pos in engine.broker.get_positions():
            if ts in frames[pos.symbol].index:
                engine.apply_bar(pos.symbol, frames[pos.symbol].loc[ts], ses.close)
        engine.scan_day(ses.day, frames)
        curve.append(engine.equity())
        previous, last = ses.day, ts
    if last is None:
        raise SystemExit("No completed sessions in that range")

    rows = [dict(r) for r in db.conn.execute("SELECT * FROM positions ORDER BY id")]
    closed = [r for r in rows if r["status"] == "CLOSED"]
    returns = [r["realized_pnl"] / (r["entry_price"] * r["initial_qty"]) for r in closed]
    wins, losses = [r for r in returns if r > 0], [r for r in returns if r <= 0]
    eq = pd.Series(curve)
    bench = frames[s.benchmark]["close"].loc[pd.Timestamp(start) : last]
    return BacktestResult(
        start=start,
        end=last.date(),
        total_return=eq.iloc[-1] / eq.iloc[0] - 1,
        benchmark_return=float(bench.iloc[-1] / bench.iloc[0] - 1),
        max_drawdown=float((eq / eq.cummax() - 1).min()),
        closed=len(closed),
        still_open=len(rows) - len(closed),
        win_rate=len(wins) / len(closed) if closed else 0.0,
        avg_win=sum(wins) / len(wins) if wins else 0.0,
        avg_loss=sum(losses) / len(losses) if losses else 0.0,
        trades=rows,
    )
