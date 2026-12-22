"""APScheduler wiring. All times are America/New_York; every job does nothing on market holidays."""
from __future__ import annotations

import logging
from datetime import datetime

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from .config import ET

log = logging.getLogger(__name__)


def _safe(fn, name):
    def run():
        now = datetime.now(ET)
        try:
            fn(now)
        except Exception:  # keep the scheduler alive; the next run retries
            log.exception("Job %s failed at %s", name, now.isoformat())

    return run


def build_scheduler(engine) -> BlockingScheduler:
    def scan(now: datetime) -> None:
        if engine.calendar.is_trading_day(now.date()):
            engine.scan(now)

    # A single worker, because the jobs share one ledger.
    sched = BlockingScheduler(
        timezone=ET,
        executors={"default": {"type": "threadpool", "max_workers": 1}},
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 60},
    )
    monitor = _safe(engine.monitor, "monitor")
    wk = "mon-fri"
    # 3 seconds after each 5-minute bar closes
    sched.add_job(monitor, CronTrigger(day_of_week=wk, hour=9, minute="35-55/5", second=3, timezone=ET), id="monitor_open")
    sched.add_job(monitor, CronTrigger(day_of_week=wk, hour="10-15", minute="*/5", second=3, timezone=ET), id="monitor")
    # A laptop asleep at 16:30 still scans if it wakes before midnight
    sched.add_job(_safe(scan, "scan"), CronTrigger(day_of_week=wk, hour=16, minute=30, timezone=ET), id="scan", misfire_grace_time=7 * 3600)
    return sched
