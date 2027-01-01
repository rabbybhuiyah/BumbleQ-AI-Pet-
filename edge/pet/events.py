"""What Bumble Q saw and did, in edge/pet-events.sqlite on this computer. Nothing here is ever sent to DeepSeek.

`observations` holds what it saw (What I see), each with the face it knew or "unknown". `telemetry` holds head movements, taps
and moods (Move my head, My feelings). Neither is a memory: those are in pet.memory.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from .rules import Rules, iso, moment, person_id

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-events.sqlite"
UNKNOWN = "unknown"
_TABLES = """
CREATE TABLE IF NOT EXISTS observations (id INTEGER PRIMARY KEY, at TEXT NOT NULL, face_id TEXT, people INTEGER NOT NULL,
 objects TEXT NOT NULL, confidence_score REAL);
CREATE TABLE IF NOT EXISTS telemetry (id INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS observations_at ON observations (at);
CREATE INDEX IF NOT EXISTS telemetry_at ON telemetry (at);
"""


class Events:
    """Without a file it keeps nothing. In privacy mode it notes nothing it sees."""

    def __init__(self, file: Path | None = None, private: Callable[[], bool] = lambda: False, rules: Rules | None = None) -> None:
        self._file, self._private, self.rules = file, private, rules or Rules()
        self._lock = threading.Lock()
        self._last: tuple = ()
        self._last_at = float("-inf")

    def _do(self, *statements: tuple[str, tuple]) -> list[tuple]:
        if self._file is None:
            return []
        try:
            with self._lock, closing(sqlite3.connect(self._file, timeout=5)) as db, db:
                db.executescript(_TABLES)
                return [row for sql, given in statements for row in db.execute(sql, given).fetchall()]
        except sqlite3.Error as exc:  # a full disk or a damaged file must not end the pet
            log.warning("could not write down an event: %s", type(exc).__name__)
            return []

    def saw(self, objects: list[str], people: int, faces: list[str], now: float) -> bool:
        """Notes what is in view when that changed, now and then. One row for each face; people without one are "unknown"."""
        if self._file is None or self._private():
            return False
        view = (tuple(sorted(objects)), people, tuple(sorted(faces)))
        if view == self._last or now - self._last_at < self.rules.observe_seconds or not (objects or people):
            return False
        self._last, self._last_at = view, now
        ids: list[str | None] = [person_id(f) for f in faces] + [UNKNOWN] * (people > len(faces))
        at, things = iso(), json.dumps(sorted(objects), ensure_ascii=False)
        self._do(*(("INSERT INTO observations (at, face_id, people, objects) VALUES (?, ?, ?, ?)", (at, face, people, things))
                   for face in ids or [None]))
        return True

    def did(self, kind: str, **detail) -> None:
        self._do(("INSERT INTO telemetry (at, kind, detail) VALUES (?, ?, ?)", (iso(), kind, json.dumps(detail, ensure_ascii=False))))

    def rows(self, table: str) -> list[tuple]:
        return self._do((f"SELECT * FROM {'observations' if table == 'observations' else 'telemetry'} ORDER BY id", ()))

    def forget_person(self, name: str) -> None:
        self._do(("DELETE FROM observations WHERE face_id = ?", (person_id(name),)))

    def tidy(self) -> None:
        before = iso(moment() - timedelta(days=self.rules.events_days))
        self._do(("DELETE FROM observations WHERE at < ?", (before,)), ("DELETE FROM telemetry WHERE at < ?", (before,)))
