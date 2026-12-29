"""What Bumble Q was taught. It stays in a file on this computer, so it survives a restart."""
from __future__ import annotations

import json
import logging
import os
from datetime import date
from pathlib import Path

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-memory.json"
MOST = 500  # facts; then the oldest go
LONGEST = 300  # letters in one fact


class Memory:
    """Read from the file every time, so facts can be corrected or deleted there by hand."""

    def __init__(self, file: Path = FILE) -> None:
        self._file = file

    def facts(self) -> list[dict[str, str]]:
        """Each {"fact": ..., "since": the day it was learned}, oldest first."""
        try:
            return self._read()
        except (OSError, ValueError):
            log.warning("the memory file cannot be read: %s", self._file.name)
            return []

    def _read(self) -> list[dict[str, str]]:
        try:
            facts = json.loads(self._file.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return []
        if not isinstance(facts, list) or not all(isinstance(f, dict) and isinstance(f.get("fact"), str) for f in facts):
            raise ValueError("not a list of facts")
        return facts

    def change(self, learned: list[str], forget: list[int] = ()) -> list[str]:
        """Adds facts and drops others, given by their number counted from 1. Returns what was new."""
        try:
            facts = self._read()
        except ValueError:  # kept for the owner to repair, never overwritten
            os.replace(self._file, self._file.with_suffix(".broken.json"))
            facts, forget = [], []
        kept = [f for n, f in enumerate(facts, 1) if n not in set(forget)]
        known = {f["fact"].casefold() for f in kept}
        new = []
        for fact in learned:
            fact = " ".join(fact.split())[:LONGEST]
            if fact and fact.casefold() not in known:
                known.add(fact.casefold())
                new.append(fact)
        if new or len(kept) != len(facts):
            kept += [{"fact": fact, "since": date.today().isoformat()} for fact in new]
            part = self._file.with_suffix(".part")
            part.write_text(json.dumps(kept[-MOST:], ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(part, self._file)  # all or nothing, also when the power fails
        return new
