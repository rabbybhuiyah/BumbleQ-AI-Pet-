"""Keeps the pet looking at whoever it is talking to."""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request
from collections.abc import Callable

from .camera import Head

log = logging.getLogger("follow")
SPEED = 0.5
WIDTHS_PER_SECOND = 0.65  # how far the picture moves at SPEED, measured on an Imou IPC-S2E
HEIGHTS_PER_SECOND = 0.22
CLOSE_ENOUGH = 0.12
SETTLE_SECONDS = 1.5  # until the video and its boxes show the new direction


def look(live_url: str, camera_id: str) -> dict:
    """What the edge agent sees now: object names, and people as x1, y1, x2, y2 in 0..1."""
    try:
        with urllib.request.urlopen(f"{live_url}/live/{camera_id}.json", timeout=2) as reply:
            return json.loads(reply.read())
    except (OSError, ValueError):
        return {"objects": [], "people": []}


def step(people: list[list[float]]) -> tuple[float, float, float] | None:
    """The turn (pan, tilt, seconds) that brings the nearest person's head to the centre."""
    if not people:
        return None
    x1, y1, x2, y2 = max(people, key=lambda p: (p[2] - p[0]) * (p[3] - p[1]))
    right = (x1 + x2) / 2 - 0.5
    down = y1 + 0.12 * (y2 - y1) - 0.35  # the head, a little above the middle
    if y1 < 0.02 and y2 > 0.98:
        down = -0.2  # they fill the picture, so the head is above it
    if abs(right) >= CLOSE_ENOUGH and abs(right) >= abs(down):
        return (SPEED if right > 0 else -SPEED), 0.0, min(abs(right) / WIDTHS_PER_SECOND, 0.8)
    if abs(down) >= CLOSE_ENOUGH:
        return 0.0, (-SPEED if down > 0 else SPEED), min(abs(down) / HEIGHTS_PER_SECOND, 0.8)
    return None


class Presence:
    """Notices when someone arrives, not every time they step out of view."""

    def __init__(self, away_seconds: float = 120.0) -> None:
        self._away, self._last_seen, self._sightings = away_seconds, float("-inf"), 0

    def arrived(self, someone: bool, now: float) -> bool:
        if not someone:
            self._sightings = 0
            return False
        self._sightings += 1
        if self._sightings < 2:  # one sighting may be a false detection
            return False
        new = now - self._last_seen > self._away
        self._last_seen = now
        return new


class Follower:
    def __init__(self, head: Head, see: Callable[[], dict]) -> None:
        self._head, self._see, self._until = head, see, 0.0
        self._turning = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    def follow(self, seconds: float) -> None:
        self._until = time.monotonic() + seconds

    def halt(self) -> None:
        """Stops following and waits for any turn already in flight to finish."""
        self._until = 0.0
        with self._turning:
            pass

    def _run(self) -> None:
        while True:
            turn = step(self._see().get("people", [])) if time.monotonic() < self._until else None
            if turn is None:
                time.sleep(0.3)
                continue
            with self._turning:
                if time.monotonic() >= self._until:  # halted while waiting to turn
                    continue
                try:
                    self._head.turn(*turn)
                except (OSError, RuntimeError) as exc:
                    log.warning("could not turn the head: %s", type(exc).__name__)
            time.sleep(SETTLE_SECONDS)
