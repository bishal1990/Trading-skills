"""APScheduler wiring. All times are America/New_York; every job no-ops on market holidays."""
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
        except Exception:  # keep the scheduler alive; the next bar retries
            log.exception("Job %s failed at %s", name, now.isoformat())

    return run


def build_scheduler(engine) -> BlockingScheduler:
    s = engine.s
    sec = str(s.bar_settle_seconds)
    sched = BlockingScheduler(timezone=ET, job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 60})
    wk = "mon-fri"
    sched.add_job(_safe(engine.premarket, "premarket"), CronTrigger(day_of_week=wk, hour=9, minute=25, timezone=ET), id="premarket")
    sched.add_job(
        _safe(engine.cache_opening_range, "opening_range"),
        CronTrigger(day_of_week=wk, hour=9, minute=30 + s.opening_buffer_mins, second=1, timezone=ET),
        id="opening_range",
    )
    # 09:35:03 ... 15:55:03 - one run per completed 5-minute candle
    sched.add_job(_safe(engine.scan, "scan"), CronTrigger(day_of_week=wk, hour="9", minute="35-55/5", second=sec, timezone=ET), id="scan_open")
    sched.add_job(_safe(engine.scan, "scan"), CronTrigger(day_of_week=wk, hour="10-15", minute="*/5", second=sec, timezone=ET), id="scan")
    sched.add_job(
        _safe(engine.flatten, "flatten"),
        CronTrigger(day_of_week=wk, hour=s.flatten_time.hour, minute=s.flatten_time.minute, timezone=ET),
        id="flatten",
    )
    sched.add_job(_safe(engine.journal, "journal"), CronTrigger(day_of_week=wk, hour=16, minute=5, timezone=ET), id="journal")
    return sched
