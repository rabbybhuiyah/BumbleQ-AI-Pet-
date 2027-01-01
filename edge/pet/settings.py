"""Bumble Q's habits, in edge/pet.json. Changes apply within seconds, without a restart.

This file is where a settings panel plugs in: it writes here, and reads the pet's
current state from pet.status. No keys belong in it; those stay in edge/.env.
"""
from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass, fields
from pathlib import Path

log = logging.getLogger("settings")
FILE = Path(__file__).resolve().parent.parent / "pet.json"
LIMITS = {"chat_every": (20, 86400), "sleepy_after": (30, 86400), "happy_for": (5, 3600), "tap_shift": (0.15, 50),
          "fidget_every": (4, 120)}


@dataclass(frozen=True)
class Settings:
    idle_motion: bool = True  # small movements when nobody talks
    fidget_every: float = 6.0  # seconds of stillness between them, about; longer when it is sleepy or sad
    chatty: bool = True  # says something by itself now and then when it sees someone
    chat_every: float = 40.0  # seconds of silence before it does; a bit more or less each time
    sounds: bool = True  # chirps besides its voice
    sleepy_after: float = 300.0  # seconds with nothing happening
    happy_for: float = 90.0  # seconds after a touch or a conversation
    tap_shift: float = 0.2  # how far a tap has to move the picture, in 480ths of its width; lower feels lighter taps


def parse(text: str) -> Settings:
    """The settings in this JSON; anything unusable is reported and keeps its default."""
    try:
        given = json.loads(text)
    except ValueError:
        given = None
    if not isinstance(given, dict):
        log.warning("pet.json is not a JSON object, using the defaults")
        return Settings()
    good = {}
    for field in fields(Settings):
        if field.name not in given:
            continue
        value = given.pop(field.name)
        if field.name in LIMITS:
            low, high = LIMITS[field.name]
            ok = type(value) in (int, float) and math.isfinite(value) and low <= value <= high
        else:
            ok = isinstance(value, bool)
        if ok:
            good[field.name] = value
        else:
            log.warning("pet.json: %s cannot be %r, using the default", field.name, value)
    if given:
        log.warning("pet.json: unknown settings %s", ", ".join(sorted(given)))
    return Settings(**good)


def save(changes: dict, path: Path = FILE) -> Settings:
    """Changes some habits and keeps the rest. Raises ValueError, and saves nothing, if one of them is unusable."""
    known = {field.name for field in fields(Settings)}
    if not changes or set(changes) - known:
        raise ValueError("unknown setting")
    for name, value in changes.items():
        if name in LIMITS:
            low, high = LIMITS[name]
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError(name)
        elif not isinstance(value, bool):
            raise ValueError(name)
    try:
        before = vars(parse(path.read_text(encoding="utf-8-sig")))
    except FileNotFoundError:
        before = {}
    fresh = path.with_suffix(".new")
    fresh.write_text(json.dumps({**before, **changes}, indent=1), encoding="utf-8")
    os.replace(fresh, path)
    return Settings(**{**before, **changes})


class Live:
    """The settings as the file has them now."""

    def __init__(self, path: Path = FILE) -> None:
        self._path, self._stamp = path, None
        self.now = Settings()
        self.refresh()

    def refresh(self) -> Settings:
        try:
            stat = self._path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stamp != self._stamp:
                self.now, self._stamp = parse(self._path.read_text(encoding="utf-8-sig")), stamp
        except FileNotFoundError:
            self.now, self._stamp = Settings(), None
        except (OSError, UnicodeDecodeError) as exc:  # being written, perhaps; keep what it had
            log.warning("could not read pet.json: %s", type(exc).__name__)
        return self.now
