"""The names Bumble Q was told for the things it sees, kept forever in edge/pet-things.json.

A thing is one of the detector's names (chair, tv, teddy bear, ...). Once it has been told what a
thing is called, that name is kept for life — this file is never pruned, unlike the everyday memory.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import date
from pathlib import Path

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-things.json"
ASK_AGAIN = 24 * 3600.0  # an unnamed thing is asked about again after this long

# What is not part of the name: "it's a ...", "that is my ...", "এটা ...", "ওটা ...".
_LEAD = re.compile(r"^\s*(?:(?:it|that|this)(?:'s| is)?\s+(?:a |an |the |my |your |our )?|(?:a |an |the |my |your |our )|"
                   r"(?:just|only|really|it is|that is) |এটা|ওটা|এটি|ওটি)\s*", re.I)
_TRAIL = re.compile(r"\s*(?:[.,!?।]|is it|called)?\s*$", re.I)


def name_from(words: str) -> str:
    """The name inside an answer like \"it's my daughter's doll\" or \"এটা ল্যাম্প\". Empty without one."""
    text = _TRAIL.sub("", _LEAD.sub("", " ".join(words.split()))).strip()
    return text[:40] if text else ""


class Things:
    """A name per detector label. Read from the file each time, so it can be corrected by hand."""

    def __init__(self, file: Path = FILE) -> None:
        self._file = file
        self._lock = threading.RLock()

    def read(self) -> dict:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            log.warning("the names of things cannot be read: %s", self._file.name)
            return {}

    def named(self, label: str) -> str:
        thing = self.read().get(label)
        return thing.get("name", "") if isinstance(thing, dict) else ""

    def should_ask(self, label: str, now: float) -> bool:
        """Whether to ask what this thing is: unnamed, and not asked about in the last day."""
        if label == "person":
            return False
        thing = self.read().get(label)
        if not isinstance(thing, dict):
            return True  # never seen this thing before: ask at once
        if thing.get("name"):
            return False
        return now - thing.get("asked", 0.0) > ASK_AGAIN

    def ask(self, label: str, now: float) -> None:
        """Notes that it asked about this thing, so it does not nag again straight away."""
        with self._lock:
            data = self.read()
            data.setdefault(label, {})["asked"] = now
            self._write(data)

    def learn(self, label: str, words: str) -> str:
        """Remembers what this thing is called, for life. Returns the name kept ("" for none)."""
        name = name_from(words)
        if not name:
            return ""
        with self._lock:
            data = self.read()
            data.setdefault(label, {})["name"] = name
            data[label]["since"] = date.today().isoformat()
            self._write(data)
        return name

    def _write(self, data: dict) -> None:
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(part, self._file)  # all or nothing
