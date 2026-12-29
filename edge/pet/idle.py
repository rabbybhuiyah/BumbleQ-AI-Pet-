"""Bumble Q's idle movements: small tilts and glances, so it looks alive when nobody talks.

Every movement ends where it began. Each also exists the other way round: at the end of
its reach the head cannot go further, and with both ways it drifts back instead of sticking.
"""
from __future__ import annotations

import random
import time

from .follow import SPEED
from .mood import SLEEPY, STYLES

HOLD_SECONDS = 0.5  # how long it looks somewhere before it looks back
Turn = tuple[float, float, float]  # pan, tilt, seconds

TILTS: list[list[Turn]] = [
    [(0.0, SPEED, 0.25), (0.0, -SPEED, 0.25)],
    [(0.0, -SPEED, 0.25), (0.0, SPEED, 0.25)],
]
GLANCES: list[list[Turn]] = [
    [(-SPEED, 0.0, 0.35), (SPEED, 0.0, 0.35)],
    [(SPEED, 0.0, 0.35), (-SPEED, 0.0, 0.35)],
    [(-SPEED, 0.0, 0.3), (SPEED, 0.0, 0.6), (-SPEED, 0.0, 0.3)],
    [(SPEED, 0.0, 0.3), (-SPEED, 0.0, 0.6), (SPEED, 0.0, 0.3)],
]
NODS_OFF: list[list[Turn]] = [  # slow
    [(0.0, -0.25, 0.5), (0.0, 0.25, 0.5)],
    [(0.0, 0.25, 0.5), (0.0, -0.25, 0.5)],
]


class Idle:
    def __init__(self, now: float, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self._quiet_since, self._share = now, self._rng.random()

    def busy(self, now: float) -> None:
        """Something is going on, so the wait starts again."""
        self._quiet_since, self._share = now, self._rng.random()

    def due(self, now: float, mood: str) -> bool:
        shortest, longest = STYLES[mood].idle
        return now - self._quiet_since >= shortest + self._share * (longest - shortest)

    def pick(self, mood: str, watching: bool) -> list[Turn]:
        """A movement for this mood; only a tilt while it watches someone, so it keeps them in view."""
        if mood == SLEEPY:
            return self._rng.choice(NODS_OFF)
        return self._rng.choice(TILTS if watching else TILTS + GLANCES)


def play(turns: list[Turn], head) -> None:
    for i, turn in enumerate(turns):
        if i:
            time.sleep(HOLD_SECONDS)
        head.turn(*turn)
