"""Command line entry point.

    python -m signal_agent run                              # scheduler (paper broker by default)
    python -m signal_agent scan                             # scan the last completed session now
    python -m signal_agent report [DATE]                    # print a saved report
    python -m signal_agent backtest 2025-01-02 2026-12-18   # test the rules on past data
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime
from pathlib import Path

from .broker import build_broker
from .config import ET, Settings
from .data import build_provider
from .db import Database
from .engine import Engine
from .notifier import build_notifier
from .universe import load_sp500


def load_universe(settings: Settings):
    return load_sp500(settings.sp500_path, Path(settings.db_path).parent / "sp500.csv", settings.sp500_refresh)


def build_engine(settings: Settings) -> Engine:
    db = Database(settings.db_path, settings.account_size)
    return Engine(settings, build_provider(settings), build_broker(settings, db), db, build_notifier(settings), load_universe(settings))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="signal_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    sub.add_parser("scan")
    r = sub.add_parser("report")
    r.add_argument("date", type=date.fromisoformat, nargs="?")
    b = sub.add_parser("backtest")
    b.add_argument("start", type=date.fromisoformat)
    b.add_argument("end", type=date.fromisoformat)
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    logging.getLogger(__name__).info(
        "Starting in %s mode%s", settings.trading_mode.upper(), " (dry run)" if not settings.is_paper and settings.live_dry_run else ""
    )

    if args.cmd == "backtest":
        from .backtest import run_backtest

        result = run_backtest(settings, build_provider(settings), load_universe(settings), args.start, args.end)
        for t in result.trades:
            print(
                f"{t['entry_time'][:10]} {t['symbol']:<5} x{t['initial_qty']:<4} in {t['entry_price']:.2f} "
                f"out {(t['exit_time'] or 'open')[:10]} {t['exit_reason'] or '':<20} P&L {t['realized_pnl']:+,.2f}"
            )
        print(result.summary())
        return 0

    engine = build_engine(settings)
    now = datetime.now(ET)
    if args.cmd == "run":
        from .scheduler import build_scheduler

        build_scheduler(engine).start()
    elif args.cmd == "scan":
        engine.scan(now)
    elif args.cmd == "report":
        day = args.date or engine.last_completed_session(now).day
        print(engine.db.report(day) or f"No report saved for {day}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
