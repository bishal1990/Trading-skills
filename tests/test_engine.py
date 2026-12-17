from datetime import date

from signal_agent.__main__ import build_engine, replay
from signal_agent.events import EventCalendar
from signal_agent.scheduler import build_scheduler


def test_replay_runs_full_session(settings):
    engine = build_engine(settings)
    replay(engine, date(2026, 12, 16))
    rows = engine.db.conn.execute("SELECT COUNT(*) AS n FROM evaluations").fetchone()["n"]
    assert rows == 77 * len(settings.watchlist)  # 09:35 .. 15:55 scans
    assert engine.broker.get_positions() == []  # flattened
    assert engine.db.conn.execute("SELECT COUNT(*) AS n FROM journal").fetchone()["n"] == 1
    assert len(engine.db.load_levels(date(2026, 12, 16))) == len(engine.symbols)


def test_holiday_is_idle(settings):
    engine = build_engine(settings)
    from datetime import datetime
    from signal_agent.config import ET

    xmas = datetime(2026, 12, 25, 10, 0, 3, tzinfo=ET)
    engine.premarket(xmas)
    assert engine.scan(xmas) == []


def test_events_yaml(tmp_path):
    p = tmp_path / "e.yaml"
    p.write_text("macro:\n  - {name: CPI, at: '2026-12-16T08:30'}\nearnings:\n  NVDA: ['2026-12-17']\n")
    cal = EventCalendar.load(p)
    assert cal.macro[0].name == "CPI"
    from datetime import datetime
    from signal_agent.config import ET

    assert cal.has_earnings("NVDA", datetime(2026, 12, 16, 10, tzinfo=ET))
    assert not cal.has_earnings("AAPL", datetime(2026, 12, 16, 10, tzinfo=ET))


def test_scheduler_jobs(settings):
    sched = build_scheduler(build_engine(settings))
    assert {j.id for j in sched.get_jobs()} == {"premarket", "opening_range", "scan_open", "scan", "flatten", "journal"}
