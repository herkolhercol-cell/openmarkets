"""SQLite persistence for immutable signals and append-only events."""

import json
import sqlite3
from pathlib import Path

from openmarkets.schemas.signal_journal import SignalEvent, SignalSnapshot


class SignalJournalRepository:
    def __init__(self, database_path: str | Path = "~/.openmarkets/signals.db"):
        self.path = Path(database_path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS signals (
                    signal_id TEXT PRIMARY KEY,
                    issued_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS signal_events (
                    event_id TEXT PRIMARY KEY,
                    signal_id TEXT NOT NULL REFERENCES signals(signal_id),
                    occurred_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_signal_events_signal
                ON signal_events(signal_id, occurred_at);
                CREATE TRIGGER IF NOT EXISTS signals_no_update
                BEFORE UPDATE ON signals BEGIN
                    SELECT RAISE(ABORT, 'signals are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS signals_no_delete
                BEFORE DELETE ON signals BEGIN
                    SELECT RAISE(ABORT, 'signals are immutable');
                END;
                CREATE TRIGGER IF NOT EXISTS events_no_update
                BEFORE UPDATE ON signal_events BEGIN
                    SELECT RAISE(ABORT, 'events are append-only');
                END;
                CREATE TRIGGER IF NOT EXISTS events_no_delete
                BEFORE DELETE ON signal_events BEGIN
                    SELECT RAISE(ABORT, 'events are append-only');
                END;
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def add_signal(self, signal: SignalSnapshot) -> str:
        payload = signal.model_dump_json()
        with self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO signals VALUES (?, ?, ?)",
                (signal.signal_id, signal.issued_at.isoformat(), payload),
            )
            row = db.execute(
                "SELECT payload FROM signals WHERE signal_id = ?",
                (signal.signal_id,),
            ).fetchone()
            if row["payload"] != payload:
                raise ValueError("Signal ID already exists with different content")
        return signal.signal_id

    def append_event(self, event: SignalEvent) -> str:
        payload = event.model_dump_json()
        with self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO signal_events VALUES (?, ?, ?, ?)",
                (event.event_id, event.signal_id, event.occurred_at.isoformat(), payload),
            )
            row = db.execute(
                "SELECT payload FROM signal_events WHERE event_id = ?",
                (event.event_id,),
            ).fetchone()
            if row["payload"] != payload:
                raise ValueError("Event ID already exists with different content")
        return event.event_id

    def list_signals(self, limit: int = 100) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT payload FROM signals ORDER BY issued_at DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def list_events(self, signal_id: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT payload FROM signal_events WHERE signal_id = ? ORDER BY occurred_at",
                (signal_id,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]
