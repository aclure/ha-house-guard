"""House Guard's own SQLite database: events with pictures, doors and reports.

It is separate from Home Assistant's history. Every method blocks, so call them in
the executor.
"""

from __future__ import annotations

from datetime import datetime
import io
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any

_LOGGER = logging.getLogger(__name__)

THUMB_WIDTH = 480

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  camera TEXT NOT NULL,
  sensor TEXT NOT NULL,
  found TEXT NOT NULL,
  level TEXT NOT NULL,
  summary TEXT NOT NULL,
  alerted INTEGER NOT NULL,
  image BLOB,
  thumb BLOB
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS doors (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  good INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS doors_ts ON doors(ts);
CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  end INTEGER NOT NULL,
  report TEXT NOT NULL
);
"""

EVENT_COLUMNS = (
    "id, ts, camera, sensor, found, level, summary, alerted, "
    "image IS NOT NULL AS picture"
)
# False alarms are counted, but they are not shown.
REAL_EVENT = "NOT (level = 'none' AND found = 'nothing')"


def _thumbnail(image: bytes) -> bytes | None:
    try:
        from PIL import Image  # noqa: PLC0415 - part of Home Assistant

        picture = Image.open(io.BytesIO(image)).convert("RGB")
        picture.thumbnail((THUMB_WIDTH, THUMB_WIDTH))
        buffer = io.BytesIO()
        picture.save(buffer, "JPEG", quality=75)
        return buffer.getvalue()
    except Exception as err:  # noqa: BLE001 - a bad picture must not stop an alert
        _LOGGER.debug("No thumbnail: %s", err)
        return None


class GuardDatabase:
    """The database file."""

    def __init__(self, path: Path) -> None:
        """Open the file, or create it."""
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, timeout=30)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            # Must come first: it only works in a new file.
            self._db.execute("PRAGMA auto_vacuum=INCREMENTAL")
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.executescript(SCHEMA)
            self._db.commit()

    def close(self) -> None:
        """Close the file."""
        with self._lock:
            self._db.close()

    def _write(self, sql: str, values: tuple[Any, ...]) -> int:
        with self._lock, self._db:
            return self._db.execute(sql, values).lastrowid or 0

    def _read(self, sql: str, values: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, values).fetchall()

    def add_event(self, when: datetime, event: dict[str, Any], alerted: bool) -> int:
        """Keep one camera check, with its picture."""
        image = event["image"]
        return self._write(
            "INSERT INTO events (ts, camera, sensor, found, level, summary, alerted,"
            " image, thumb) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                int(when.timestamp()),
                event["camera"],
                event["sensor"],
                event["found"],
                event["level"],
                event["summary"],
                alerted,
                image,
                _thumbnail(image) if image else None,
            ),
        )

    def add_door(self, when: datetime, kind: str, text: str, good: bool) -> None:
        """Keep one lock change or door check."""
        self._write(
            "INSERT INTO doors (ts, kind, text, good) VALUES (?, ?, ?, ?)",
            (int(when.timestamp()), kind, text, good),
        )

    def add_report(self, report: dict[str, Any]) -> int:
        """Keep a report."""
        return self._write(
            "INSERT INTO reports (end, report) VALUES (?, ?)",
            (report["end"], json.dumps(report)),
        )

    def delete_report(self, report_id: int) -> None:
        """Delete a report."""
        self._write("DELETE FROM reports WHERE id = ?", (report_id,))

    def between(self, start: datetime, end: datetime) -> dict[str, list[dict]]:
        """Everything that happened during a watch."""
        span = (int(start.timestamp()), int(end.timestamp()))
        where = "WHERE ts BETWEEN ? AND ? ORDER BY ts, id"
        return {
            "events": [
                dict(row)
                for row in self._read(f"SELECT {EVENT_COLUMNS} FROM events {where}", span)
            ],
            "doors": [
                dict(row)
                for row in self._read(f"SELECT ts, kind, text, good FROM doors {where}", span)
            ],
        }

    def events(self, before: int | None, level: str | None, limit: int) -> list[dict]:
        """The newest events, for the history page."""
        sql = f"SELECT {EVENT_COLUMNS} FROM events WHERE {REAL_EVENT}"
        values: list[Any] = []
        if before:
            sql += " AND id < ?"
            values.append(before)
        if level:
            sql += " AND level = ?"
            values.append(level)
        rows = self._read(f"{sql} ORDER BY id DESC LIMIT ?", (*values, limit))
        return [dict(row) for row in rows]

    def reports(self, before: int | None, limit: int) -> list[dict[str, Any]]:
        """The newest reports."""
        sql, values = "SELECT id, report FROM reports", ()
        if before:
            sql, values = f"{sql} WHERE id < ?", (before,)
        rows = self._read(f"{sql} ORDER BY id DESC LIMIT ?", (*values, limit))
        return [json.loads(row["report"]) | {"id": row["id"]} for row in rows]

    def last_report(self) -> dict[str, Any] | None:
        """The newest report, if there is one."""
        return next(iter(self.reports(None, 1)), None)

    def image(self, event_id: int, size: str) -> bytes | None:
        """The picture of an event, or its thumbnail."""
        column = "COALESCE(thumb, image)" if size == "thumb" else "image"
        rows = self._read(f"SELECT {column} FROM events WHERE id = ?", (event_id,))
        return rows[0][0] if rows else None

    def clean_up(self, cutoff: datetime) -> None:
        """Delete old events with their pictures. Reports stay."""
        for table in ("events", "doors"):
            self._write(
                f"DELETE FROM {table} WHERE ts < ?", (int(cutoff.timestamp()),)
            )
        # Give the space back to the disk.
        self._read("PRAGMA incremental_vacuum")
