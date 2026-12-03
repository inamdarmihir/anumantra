import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

DB_PATH = os.environ.get("ANUMANTRA_DB", "anumantra.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS issues (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    area TEXT NOT NULL,
    photo_path TEXT,
    reporter_name TEXT NOT NULL,
    reporter_email TEXT NOT NULL,
    show_name INTEGER NOT NULL DEFAULT 0,
    auto_escalate INTEGER NOT NULL DEFAULT 0,
    category TEXT,
    severity INTEGER,
    confidence REAL,
    summary TEXT,
    ward_office TEXT,
    chain_json TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    stage INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS petitions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    stage INTEGER NOT NULL,
    to_json TEXT NOT NULL,
    cc_json TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'draft',
    sent_at TEXT,
    delivery TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issue_id INTEGER NOT NULL REFERENCES issues(id),
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    note TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def log_event(conn, issue_id: int, kind: str, note: str) -> None:
    conn.execute(
        "INSERT INTO events (issue_id, at, kind, note) VALUES (?,?,?,?)",
        (issue_id, now(), kind, note),
    )


def chain_of(issue) -> list[dict]:
    return json.loads(issue["chain_json"] or "[]")
