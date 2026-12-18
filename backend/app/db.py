"""SQLite persistence. Raw reports are append-only; AI output lives in `incidents`."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from .config import settings

_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id              TEXT PRIMARY KEY,
    source          TEXT NOT NULL,
    modality        TEXT NOT NULL,          -- text | image | audio | video | mixed
    raw_text        TEXT,
    media_path      TEXT,
    media_mime      TEXT,
    media_name      TEXT,
    reporter_lat    REAL,
    reporter_lng    REAL,
    location_hint   TEXT,
    reporter_contact TEXT,
    submitted_at    TEXT NOT NULL,          -- when the citizen sent it (as reported)
    received_at     TEXT NOT NULL,          -- when RESQMESH stored it
    is_simulated    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS incidents (
    id                    TEXT PRIMARY KEY,
    report_id             TEXT NOT NULL REFERENCES reports(id),
    summary               TEXT,
    summary_hi            TEXT,
    extraction            TEXT,             -- JSON
    location_text         TEXT,
    lat                   REAL,
    lng                   REAL,
    location_source       TEXT,             -- gps | gazetteer | unverified
    location_match        TEXT,
    severity              TEXT,             -- AI/rules severity
    severity_score        REAL,
    severity_factors      TEXT,             -- JSON
    confidence            REAL,
    reasoning             TEXT,
    duplicate_group       TEXT,
    duplicate_of          TEXT,
    duplicate_score       REAL,
    duplicate_evidence    TEXT,             -- JSON
    group_locked          INTEGER NOT NULL DEFAULT 0,  -- operator detached / set group manually
    status                TEXT NOT NULL DEFAULT 'new',
    recommended_resources TEXT,             -- JSON
    recommended_actions   TEXT,             -- JSON
    approved_resources    TEXT,             -- JSON
    ai_mode               TEXT,             -- gemini | fallback | mixed
    trace                 TEXT,             -- JSON
    embedding             TEXT,             -- JSON list[float]
    operator_severity     TEXT,
    operator_note         TEXT,
    created_at            TEXT NOT NULL,
    updated_at            TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resources (
    type       TEXT PRIMARY KEY,
    label      TEXT NOT NULL,
    label_hi   TEXT,
    unit       TEXT,
    total      INTEGER NOT NULL,
    available  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id TEXT,
    actor       TEXT NOT NULL,
    action      TEXT NOT NULL,
    before      TEXT,
    after       TEXT,
    reason      TEXT,
    at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sitreps (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at  TEXT NOT NULL,
    mode        TEXT NOT NULL,
    english     TEXT NOT NULL,
    hindi       TEXT NOT NULL,
    stats       TEXT
);

CREATE INDEX IF NOT EXISTS idx_incidents_group ON incidents(duplicate_group);
CREATE INDEX IF NOT EXISTS idx_incidents_report ON incidents(report_id);
"""

JSON_FIELDS = {
    "extraction", "severity_factors", "recommended_resources", "recommended_actions",
    "approved_resources", "trace", "embedding", "duplicate_evidence", "stats", "before", "after",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.database_path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    with _lock:
        conn = _connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_db() -> None:
    with tx() as conn:
        conn.executescript(SCHEMA)


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    out = dict(row)
    for k in JSON_FIELDS & out.keys():
        if out[k] is not None:
            try:
                out[k] = json.loads(out[k])
            except (TypeError, json.JSONDecodeError):
                pass
    return out


def dumps(value: Any) -> str | None:
    return None if value is None else json.dumps(value, ensure_ascii=False)


def query(sql: str, params: tuple | dict = ()) -> list[dict[str, Any]]:
    with tx() as conn:
        return [row_to_dict(r) for r in conn.execute(sql, params).fetchall()]


def query_one(sql: str, params: tuple | dict = ()) -> dict[str, Any] | None:
    with tx() as conn:
        return row_to_dict(conn.execute(sql, params).fetchone())


def execute(sql: str, params: tuple | dict = ()) -> None:
    with tx() as conn:
        conn.execute(sql, params)


def audit(incident_id: str | None, actor: str, action: str, before: Any = None, after: Any = None,
          reason: str | None = None) -> None:
    execute(
        "INSERT INTO audit_log (incident_id, actor, action, before, after, reason, at) VALUES (?,?,?,?,?,?,?)",
        (incident_id, actor, action, dumps(before), dumps(after), reason, now_iso()),
    )
