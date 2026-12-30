"""Who Bumble Q knows: one record for each person, in edge/pet-people.json on this computer.

The record holds the name, the voice print, when they first and last met, and what they allowed. The numbers for a
face stay in pet.faces and what a person told it in pet.memory, both under the same name.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from datetime import date
from pathlib import Path

import numpy as np

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-people.json"


class People:
    def __init__(self, file: Path = FILE) -> None:
        self._file, self._lock = file, threading.RLock()
        self._people: list[dict] = self._load()

    def _load(self) -> list[dict]:
        try:
            people = json.loads(self._file.read_text(encoding="utf-8"))
            if not isinstance(people, list) or not all(isinstance(p, dict) and isinstance(p.get("name"), str) for p in people):
                raise ValueError
            for p in people:
                np.array(p.get("voice") or [], np.float32)  # a damaged print must not end the pet later
            return people
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError):
            log.warning("the file with people cannot be read, so it is set aside")
            os.replace(self._file, self._file.with_suffix(".broken.json"))
            return []

    def _save(self) -> None:
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps(self._people, ensure_ascii=False), encoding="utf-8")
        os.replace(part, self._file)

    def find(self, name: str) -> dict | None:
        """The person with this name, in English letters or Bangla script."""
        wanted = name.casefold().strip()
        return next((p for p in self._people if wanted and wanted in (p["name"].casefold(), p.get("bn", "").casefold())), None)

    def all(self) -> list[dict]:
        """Everyone, without the prints: name, bn, first, last, and whether it knows the voice."""
        with self._lock:
            return [{**{k: v for k, v in p.items() if k != "voice"}, "voice": bool(p.get("voice"))} for p in self._people]

    def met(self, name: str, bangla: str = "") -> None:
        """Notes that it met someone it may remember. Makes their record the first time."""
        today = date.today().isoformat()
        with self._lock:
            person = self.find(name) or (self.find(bangla) if bangla else None)
            if person is None:
                self._people.append({"name": name, "bn": bangla or name, "first": today, "last": today})
            elif person.get("last") == today:
                return
            else:
                person["last"] = today
            self._save()

    def keep_voice(self, name: str, print_: np.ndarray) -> None:
        """Keeps how someone sounds. Only after they said yes."""
        with self._lock:
            person = self.find(name)
            if person is None:
                self.met(name)
                person = self.find(name)
            person["voice"] = [round(float(x), 5) for x in np.asarray(print_, np.float32) / np.linalg.norm(print_)]
            self._save()

    def voices(self) -> dict[str, np.ndarray]:
        with self._lock:
            return {p["name"]: np.array(p["voice"], np.float32) for p in self._people if p.get("voice")}

    def owner(self) -> str:
        """Whose pet it is, once that was chosen."""
        return next((p["name"] for p in self._people if p.get("owner")), "")

    def choose_owner(self, name: str) -> bool:
        with self._lock:
            person = self.find(name)
            if person is None:
                return False
            for p in self._people:
                p.pop("owner", None)
            person["owner"] = True
            self._save()
            return True

    def forget(self, name: str) -> bool:
        with self._lock:
            person = self.find(name)
            if person is None:
                return False
            self._people.remove(person)
            self._save()
            return True
