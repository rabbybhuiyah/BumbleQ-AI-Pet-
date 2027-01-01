"""Announcements the owner saved to use again, such as "Dinner is ready!", in edge/pet-says.json."""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-says.json"
MOST = 30


class Lines:
    def __init__(self, file: Path = FILE) -> None:
        self._file, self._lock = file, threading.Lock()

    def all(self) -> list[str]:
        try:
            lines = json.loads(self._file.read_text(encoding="utf-8"))
            return [line for line in lines if isinstance(line, str)][:MOST] if isinstance(lines, list) else []
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            log.warning("the saved announcements cannot be read")
            return []

    def keep(self, line: str) -> bool:
        """Whether it was new and there was room."""
        with self._lock:
            lines = self.all()
            if line in lines or len(lines) >= MOST:
                return False
            self._write([*lines, line])
            return True

    def drop(self, line: str) -> bool:
        with self._lock:
            lines = self.all()
            if line not in lines:
                return False
            self._write([x for x in lines if x != line])
            return True

    def _write(self, lines: list[str]) -> None:
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps(lines, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(part, self._file)
