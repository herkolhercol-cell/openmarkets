"""SQLite persistence for immutable signals and append-only events."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from openmarkets.schemas.signal_journal import SignalEvent, SignalSnapshot

JOURNAL_FORMAT = "openmarkets-signal-journal"
JOURNAL_VERSION = 1


class SignalJournalRepository:
    def __init__(self, database_path: str | Path = "~/.openmarkets/signals.db"):
        self.path = Path(database_path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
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
        with closing(self._connect()) as db, db:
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
        with closing(self._connect()) as db, db:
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
        with closing(self._connect()) as db, db:
            rows = db.execute(
                "SELECT payload FROM signals ORDER BY issued_at DESC LIMIT ?",
                (max(1, min(limit, 500)),),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def list_events(self, signal_id: str) -> list[dict]:
        with closing(self._connect()) as db, db:
            rows = db.execute(
                "SELECT payload FROM signal_events WHERE signal_id = ? ORDER BY occurred_at",
                (signal_id,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]


    def export_data(self) -> dict[str, object]:
        """Return a complete, versioned snapshot of signals and their events."""
        with closing(self._connect()) as db, db:
            signals = db.execute(
                "SELECT payload FROM signals ORDER BY issued_at, signal_id"
            ).fetchall()
            events = db.execute(
                "SELECT payload FROM signal_events ORDER BY occurred_at, event_id"
            ).fetchall()
        return {
            "format": JOURNAL_FORMAT,
            "version": JOURNAL_VERSION,
            "signals": [json.loads(row["payload"]) for row in signals],
            "events": [json.loads(row["payload"]) for row in events],
        }

    def import_data(self, data: dict[str, object]) -> dict[str, int]:
        """Validate and atomically merge a versioned journal export."""
        if data.get("format") != JOURNAL_FORMAT or data.get("version") != JOURNAL_VERSION:
            raise ValueError("Unsupported signal journal export format or version")

        raw_signals = data.get("signals")
        raw_events = data.get("events")
        if not isinstance(raw_signals, list) or not isinstance(raw_events, list):
            raise ValueError("Signal journal export must contain signals and events lists")

        signals = [SignalSnapshot.model_validate(item) for item in raw_signals]
        events = [SignalEvent.model_validate(item) for item in raw_events]
        signal_payloads = [(item, item.model_dump_json()) for item in signals]
        event_payloads = [(item, item.model_dump_json()) for item in events]

        signal_ids = [item.signal_id for item in signals]
        event_ids = [item.event_id for item in events]
        if len(signal_ids) != len(set(signal_ids)):
            raise ValueError("Export contains duplicate signal IDs")
        if len(event_ids) != len(set(event_ids)):
            raise ValueError("Export contains duplicate event IDs")

        signals_imported = 0
        events_imported = 0
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for signal, payload in signal_payloads:
                cursor = db.execute(
                    "INSERT OR IGNORE INTO signals VALUES (?, ?, ?)",
                    (signal.signal_id, signal.issued_at.isoformat(), payload),
                )
                signals_imported += cursor.rowcount
                row = db.execute(
                    "SELECT payload FROM signals WHERE signal_id = ?",
                    (signal.signal_id,),
                ).fetchone()
                if row["payload"] != payload:
                    raise ValueError(f"Signal ID conflict: {signal.signal_id}")

            for event, payload in event_payloads:
                parent = db.execute(
                    "SELECT 1 FROM signals WHERE signal_id = ?", (event.signal_id,)
                ).fetchone()
                if parent is None:
                    raise ValueError(f"Event references unknown signal ID: {event.signal_id}")
                cursor = db.execute(
                    "INSERT OR IGNORE INTO signal_events VALUES (?, ?, ?, ?)",
                    (event.event_id, event.signal_id, event.occurred_at.isoformat(), payload),
                )
                events_imported += cursor.rowcount
                row = db.execute(
                    "SELECT payload FROM signal_events WHERE event_id = ?",
                    (event.event_id,),
                ).fetchone()
                if row["payload"] != payload:
                    raise ValueError(f"Event ID conflict: {event.event_id}")

        return {"signals_imported": signals_imported, "events_imported": events_imported}
