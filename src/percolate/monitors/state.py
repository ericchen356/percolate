"""What one path has already ingested, judged and sent, in SQLite (context doc §11.8)."""

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from percolate.types import SentRecord

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS judged (
    monitor_id TEXT, story_id TEXT, copy_group TEXT,
    PRIMARY KEY (monitor_id, story_id, copy_group)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sent (
    seq INTEGER PRIMARY KEY,
    alert_id TEXT UNIQUE NOT NULL,
    monitor_id TEXT NOT NULL,
    story_id TEXT NOT NULL,
    facts_digest TEXT NOT NULL,
    facts TEXT NOT NULL,
    sent_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sent_by_story ON sent (monitor_id, story_id);
"""


class SqliteSentState:
    """Every write is committed at once, so a restart neither repeats nor forgets an alert.

    Without a path the store lives in memory. A replay uses that, because it must start empty.
    """

    def __init__(self, ttl_days: float, path: Path | None = None) -> None:
        self._ttl = timedelta(days=ttl_days)
        self._db = sqlite3.connect(path or ":memory:", isolation_level=None)
        self._db.executescript(_SCHEMA)

    def mark_event(self, event_id: str) -> bool:
        return self._insert("events (event_id)", event_id)

    def sent_facts(self, monitor_id: str, story_id: str, at: datetime) -> tuple[str, ...]:
        rows = self._db.execute(
            "SELECT facts FROM sent WHERE monitor_id = ? AND story_id = ? AND sent_at >= ? "
            "ORDER BY seq",
            (monitor_id, story_id, (at - self._ttl).timestamp()),
        )
        return tuple(fact for (facts,) in rows for fact in json.loads(facts))

    def was_judged(self, monitor_id: str, story_id: str, copy_group: str) -> bool:
        row = self._db.execute(
            "SELECT 1 FROM judged WHERE monitor_id = ? AND story_id = ? AND copy_group = ?",
            (monitor_id, story_id, copy_group),
        )
        return row.fetchone() is not None

    def mark_judged(self, monitor_id: str, story_id: str, copy_group: str) -> None:
        self._insert("judged (monitor_id, story_id, copy_group)", monitor_id, story_id, copy_group)

    def record_sent(self, record: SentRecord) -> bool:
        return self._insert(
            "sent (alert_id, monitor_id, story_id, facts_digest, facts, sent_at)",
            record.alert_id,
            record.monitor_id,
            record.story_id,
            record.facts_digest,
            json.dumps(record.facts),
            record.sent_at.timestamp(),
        )

    def _insert(self, target: str, *values: str | float) -> bool:
        """True if the row is new."""
        marks = ", ".join("?" * len(values))
        done = self._db.execute(f"INSERT OR IGNORE INTO {target} VALUES ({marks})", values)
        return done.rowcount == 1
