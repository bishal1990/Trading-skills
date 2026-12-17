"""Command line entry point.

    python -m signal_agent run                 # live scheduler (paper broker by default)
    python -m signal_agent scan-once           # one scan right now
    python -m signal_agent replay 2026-12-16   # replay a past session bar by bar
    python -m signal_agent journal [DATE]      # rebuild/send a day's journal
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime, timedelta

from .broker import build_broker
from .config import ET, Settings
from .data import build_provider
from .db import Database
from .engine import Engine
from .notifier import build_notifier


def build_engine(settings: Settings) -> Engine:
    db = Database(settings.db_path, settings.account_size)
    return Engine(settings, build_provider(settings), build_broker(settings, db), db, build_notifier(settings))


def replay(engine: Engine, day: date) -> None:
    """Drive every scheduled job over a past session using only data available at each step."""
    session = engine.calendar.session(day)
    if session is None:
        raise SystemExit(f"{day} is not a trading day")
    engine.premarket(session.open - timedelta(minutes=5))
    t = session.open + timedelta(minutes=5)
    or_time = session.open + timedelta(minutes=engine.s.opening_buffer_mins)
    while t <= session.close - timedelta(minutes=5):
        if t == or_time:
            engine.cache_opening_range(t)
        engine.scan(t + timedelta(seconds=engine.s.bar_settle_seconds))
        t += timedelta(minutes=5)
    engine.flatten(session.close - timedelta(minutes=5))
    engine.journal(session.close + timedelta(minutes=5))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="signal_agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run")
    sub.add_parser("scan-once")
    r = sub.add_parser("replay")
    r.add_argument("date", type=date.fromisoformat)
    j = sub.add_parser("journal")
    j.add_argument("date", type=date.fromisoformat, nargs="?")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings.from_env()
    logging.getLogger(__name__).info(
        "Starting in %s mode%s", settings.trading_mode.upper(), " (dry run)" if not settings.is_paper and settings.live_dry_run else ""
    )
    engine = build_engine(settings)

    if args.cmd == "run":
        from .scheduler import build_scheduler

        build_scheduler(engine).start()
    elif args.cmd == "scan-once":
        engine.scan(datetime.now(ET))
    elif args.cmd == "replay":
        replay(engine, args.date)
    elif args.cmd == "journal":
        d = args.date or datetime.now(ET).date()
        print(engine.journal(datetime.combine(d, datetime.min.time(), tzinfo=ET).replace(hour=16, minute=5)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
