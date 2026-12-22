"""SQLite telemetry and paper ledger."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS evaluations (
    day TEXT NOT NULL,
    symbol TEXT NOT NULL,
    status TEXT NOT NULL,
    reasons TEXT,
    metrics TEXT,
    PRIMARY KEY (day, symbol)
);

CREATE TABLE IF NOT EXISTS pending (
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    day TEXT NOT NULL,          -- session whose close produced the order
    rank INTEGER NOT NULL DEFAULT 0,
    pivot REAL,
    base_low REAL,
    close REAL,
    reason TEXT,
    PRIMARY KEY (symbol, side)
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty INTEGER NOT NULL,
    price REAL,
    status TEXT NOT NULL,
    note TEXT
);

CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY,
    symbol TEXT NOT NULL,
    qty INTEGER NOT NULL,
    initial_qty INTEGER NOT NULL,
    entry_price REAL NOT NULL,
    entry_time TEXT NOT NULL,
    initial_stop REAL NOT NULL,
    stop REAL NOT NULL,
    last_price REAL NOT NULL,
    checked_until TEXT NOT NULL,
    ref_day TEXT NOT NULL,
    ref_close REAL NOT NULL,
    realized_pnl REAL NOT NULL DEFAULT 0,
    exit_price REAL,
    exit_time TEXT,
    exit_reason TEXT,
    status TEXT NOT NULL DEFAULT 'OPEN'
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_open_symbol ON positions(symbol) WHERE status='OPEN';

CREATE TABLE IF NOT EXISTS cash (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    balance REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    day TEXT PRIMARY KEY,
    body TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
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

    def save_scan(self, day: date, evaluations: list, pending: list[dict]) -> None:
        """Replace everything a scan of `day` produced, so running it twice is harmless."""
        d = day.isoformat()
        with self.conn as c:
            c.execute("DELETE FROM evaluations WHERE day=?", (d,))
            c.executemany(
                "INSERT INTO evaluations (day, symbol, status, reasons, metrics) VALUES (?,?,?,?,?)",
                [(d, e.symbol, e.status, json.dumps(e.reasons), json.dumps(e.metrics)) for e in evaluations],
            )
            c.execute("DELETE FROM pending WHERE side='BUY' OR day=?", (d,))
            c.executemany(
                "INSERT OR REPLACE INTO pending (symbol, side, day, rank, pivot, base_low, close, reason)"
                " VALUES (:symbol, :side, :day, :rank, :pivot, :base_low, :close, :reason)",
                [{"day": d, "rank": 0, "pivot": None, "base_low": None, "close": None, "reason": "", **p} for p in pending],
            )

    def pending(self, side: str) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM pending WHERE side=? ORDER BY rank, symbol", (side,)).fetchall()

    def drop_pending(self, symbol: str, side: str) -> None:
        with self.conn as c:
            c.execute("DELETE FROM pending WHERE symbol=? AND side=?", (symbol, side))

    def scanned(self, day: date) -> bool:
        return self.conn.execute("SELECT 1 FROM evaluations WHERE day=? LIMIT 1", (day.isoformat(),)).fetchone() is not None

    def mark(self, position_id: int, price: float, checked_until: datetime) -> None:
        with self.conn as c:
            c.execute("UPDATE positions SET last_price=?, checked_until=? WHERE id=?", (price, checked_until.isoformat(), position_id))

    def apply_split(self, position_id: int, ratio: float, ref_close: float) -> None:
        """Restate a position after a split: `ratio` new shares for each old one."""
        with self.conn as c:
            c.execute(
                "UPDATE positions SET qty=CAST(ROUND(qty*:r) AS INTEGER), initial_qty=CAST(ROUND(initial_qty*:r) AS INTEGER),"
                " entry_price=entry_price/:r, initial_stop=initial_stop/:r, stop=stop/:r, last_price=last_price/:r,"
                " ref_close=:c WHERE id=:id",
                {"r": ratio, "c": ref_close, "id": position_id},
            )

    def save_report(self, day: date, body: str) -> None:
        with self.conn as c:
            c.execute("INSERT OR REPLACE INTO reports (day, body) VALUES (?,?)", (day.isoformat(), body))

    def report(self, day: date) -> str | None:
        row = self.conn.execute("SELECT body FROM reports WHERE day=?", (day.isoformat(),)).fetchone()
        return row["body"] if row else None

    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.conn as c:
            c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?,?)", (key, value))
