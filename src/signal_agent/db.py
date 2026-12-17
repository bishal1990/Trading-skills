"""SQLite telemetry and paper ledger."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY,
    scan_time TEXT NOT NULL,
    bar_time TEXT,
    symbol TEXT NOT NULL,
    direction TEXT,
    passed INTEGER NOT NULL,
    reasons TEXT,
    metrics TEXT
);
CREATE INDEX IF NOT EXISTS ix_eval_scan ON evaluations(scan_time);

CREATE TABLE IF NOT EXISTS levels (
    day TEXT NOT NULL,
    symbol TEXT NOT NULL,
    data TEXT NOT NULL,
    PRIMARY KEY (day, symbol)
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    contract TEXT NOT NULL,
    underlying TEXT NOT NULL,
    side TEXT NOT NULL,
    qty INTEGER NOT NULL,
    price REAL,
    status TEXT NOT NULL,
    synthetic INTEGER NOT NULL DEFAULT 1,
    note TEXT
);

CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY,
    contract TEXT NOT NULL,
    underlying TEXT NOT NULL,
    right_ TEXT NOT NULL,
    strike REAL NOT NULL,
    expiry TEXT NOT NULL,
    qty INTEGER NOT NULL,
    entry_price REAL NOT NULL,
    entry_time TEXT NOT NULL,
    entry_underlying REAL NOT NULL,
    iv REAL NOT NULL,
    exit_price REAL,
    exit_time TEXT,
    exit_reason TEXT,
    pnl REAL,
    status TEXT NOT NULL DEFAULT 'OPEN'
);

CREATE TABLE IF NOT EXISTS cash (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    balance REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS journal (
    day TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    body TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: str, starting_cash: float = 25_000.0):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.execute("INSERT OR IGNORE INTO cash (id, balance) VALUES (1, ?)", (starting_cash,))
        self.conn.commit()

    # ---- telemetry ----
    def log_evaluation(self, scan_time: datetime, ev) -> None:
        self.conn.execute(
            "INSERT INTO evaluations (scan_time, bar_time, symbol, direction, passed, reasons, metrics) VALUES (?,?,?,?,?,?,?)",
            (
                scan_time.isoformat(),
                ev.bar_time.isoformat() if ev.bar_time else None,
                ev.symbol,
                ev.direction,
                int(ev.passed),
                json.dumps(ev.reasons),
                json.dumps(ev.metrics, default=str),
            ),
        )
        self.conn.commit()

    def save_levels(self, day: date, symbol: str, data: dict) -> None:
        self.conn.execute(
            "INSERT INTO levels (day, symbol, data) VALUES (?,?,?) ON CONFLICT(day, symbol) DO UPDATE SET data=excluded.data",
            (day.isoformat(), symbol, json.dumps(data)),
        )
        self.conn.commit()

    def load_levels(self, day: date) -> dict[str, dict]:
        rows = self.conn.execute("SELECT symbol, data FROM levels WHERE day=?", (day.isoformat(),)).fetchall()
        return {r["symbol"]: json.loads(r["data"]) for r in rows}

    def evaluations_for_day(self, day: date) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM evaluations WHERE substr(scan_time,1,10)=? ORDER BY id", (day.isoformat(),)
        ).fetchall()

    def save_journal(self, day: date, created_at: datetime, body: str) -> None:
        self.conn.execute(
            "INSERT INTO journal (day, created_at, body) VALUES (?,?,?) ON CONFLICT(day) DO UPDATE SET body=excluded.body, created_at=excluded.created_at",
            (day.isoformat(), created_at.isoformat(), body),
        )
        self.conn.commit()
