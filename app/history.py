"""History of sound events, stored in a small SQLite database (data/alerts.db).

One row per EVENT (not per detection):
  name, kind (alert / sound), start time, end time, duration, occurrence count,
  peak confidence, source (live / file) and file name.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "alerts.db"

COLUMNS = ["id", "sound", "name", "kind", "color", "source", "file_name",
           "start_time", "end_time", "duration", "occurrences", "confidence", "ongoing", "file_offset"]


class History:
    def __init__(self, path: Path = DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.conn.execute("""CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sound TEXT, name TEXT, kind TEXT, color TEXT, source TEXT, file_name TEXT,
                start_time REAL, end_time REAL, duration REAL, occurrences INTEGER,
                confidence REAL, ongoing INTEGER, file_offset REAL)""")
            # Events left "ongoing" by a crash or a closed laptop are finished now.
            self.conn.execute("UPDATE events SET ongoing = 0 WHERE ongoing = 1")
            self._migrate_old_alerts()
            self.conn.commit()

    def _migrate_old_alerts(self):
        """Older versions stored single alerts. Copy them in once as 1-time events."""
        has_old = self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='alerts'").fetchone()
        if not has_old or self.conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]:
            return
        self.conn.execute("""INSERT INTO events (sound, name, kind, color, source, file_name,
            start_time, end_time, duration, occurrences, confidence, ongoing, file_offset)
            SELECT sound, name, 'alert', color, source, NULL, time, time, 0, 1, confidence, 0, NULL
            FROM alerts ORDER BY id""")

    # ---------- write ----------
    def start_event(self, ev: dict, wall0: float, source: str, file_name: str | None = None) -> int:
        with self.lock:
            cur = self.conn.execute(
                """INSERT INTO events (sound, name, kind, color, source, file_name, start_time,
                   end_time, duration, occurrences, confidence, ongoing, file_offset)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (ev["key"], ev["name"], ev["kind"], ev.get("color"), source, file_name,
                 wall0 + ev["start"], wall0 + ev["end"], ev["duration"], ev["occurrences"],
                 ev["peak"], int(ev["open"]), ev["start"] if source == "file" else None))
            self.conn.commit()
            return cur.lastrowid

    def update_event(self, db_id: int, ev: dict, wall0: float):
        with self.lock:
            self.conn.execute(
                "UPDATE events SET end_time=?, duration=?, occurrences=?, confidence=?, ongoing=? WHERE id=?",
                (wall0 + ev["end"], ev["duration"], ev["occurrences"], ev["peak"], int(ev["open"]), db_id))
            self.conn.commit()

    # ---------- read ----------
    def events(self, limit: int = 200, kind: str | None = None) -> list[dict]:
        sql = f"SELECT {', '.join(COLUMNS)} FROM events"
        args: list = []
        if kind:
            sql += " WHERE kind = ?"
            args.append(kind)
        sql += " ORDER BY start_time DESC, id DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            rows = self.conn.execute(sql, args).fetchall()
        return [dict(zip(COLUMNS, r)) for r in rows]

    def clear(self):
        with self.lock:
            self.conn.execute("DELETE FROM events")
            self.conn.execute("DROP TABLE IF EXISTS alerts")
            self.conn.commit()


class EventRecorder:
    """Saves the event changes of one live session or one file into History."""

    def __init__(self, history: History, source: str, wall0: float | None = None,
                 file_name: str | None = None, save_sounds: bool = True):
        self.history = history
        self.source = source
        self.file_name = file_name
        self.wall0 = time.time() if wall0 is None else wall0
        self.save_sounds = save_sounds   # also store everyday sounds (Speech, Music...)
        self.db_ids: dict[int, int] = {}  # tracker event id -> database row id

    def record(self, changes: list[dict]):
        for c in changes:
            ev = c["event"]
            if ev["kind"] == "sound" and not self.save_sounds:
                continue
            if ev["id"] not in self.db_ids:
                self.db_ids[ev["id"]] = self.history.start_event(ev, self.wall0, self.source, self.file_name)
            elif c["type"] in ("repeat", "end") or c["type"] == "update":
                self.history.update_event(self.db_ids[ev["id"]], ev, self.wall0)
            ev["db_id"] = self.db_ids[ev["id"]]
            ev["start_time"] = self.wall0 + ev["start"]
            ev["end_time"] = self.wall0 + ev["end"]
