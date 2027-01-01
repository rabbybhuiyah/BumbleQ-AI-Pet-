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
STILL_GAP = 2.0  # it always keeps still this long between movements, so that it can feel a tap
USUAL = 6.0  # seconds between movements that the moods are made for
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
DIAGONALS: list[list[Turn]] = [  # looks up a corner and back down the other way
    [(-SPEED, SPEED, 0.3), (SPEED, -SPEED, 0.3), (SPEED, -SPEED, 0.3), (-SPEED, SPEED, 0.3)],
    [(SPEED, SPEED, 0.3), (-SPEED, -SPEED, 0.3), (-SPEED, -SPEED, 0.3), (SPEED, SPEED, 0.3)],
    [(SPEED, -SPEED, 0.3), (-SPEED, SPEED, 0.3), (-SPEED, SPEED, 0.3), (SPEED, -SPEED, 0.3)],
    [(-SPEED, -SPEED, 0.3), (SPEED, SPEED, 0.3), (SPEED, SPEED, 0.3), (-SPEED, -SPEED, 0.3)],
]
SWEEPS: list[list[Turn]] = [  # a longer, slower look around the room and back
    [(-SPEED, 0.0, 0.5), (-SPEED, 0.0, 0.5), (SPEED, 0.0, 0.5), (SPEED, 0.0, 0.5)],
    [(SPEED, 0.0, 0.5), (SPEED, 0.0, 0.5), (-SPEED, 0.0, 0.5), (-SPEED, 0.0, 0.5)],
    [(-SPEED, 0.0, 0.4), (SPEED, 0.0, 0.4), (SPEED, 0.0, 0.4), (-SPEED, 0.0, 0.4)],
    [(SPEED, 0.0, 0.4), (-SPEED, 0.0, 0.4), (-SPEED, 0.0, 0.4), (SPEED, 0.0, 0.4)],
]
NODS_OFF: list[list[Turn]] = [  # slow
    [(0.0, -0.25, 0.5), (0.0, 0.25, 0.5)],
    [(0.0, 0.25, 0.5), (0.0, -0.25, 0.5)],
]
EVERY = TILTS + GLANCES + DIAGONALS + SWEEPS + NODS_OFF


def flowing(turns: list[Turn]) -> list[Turn]:
    """The same way twice in a row is one longer movement, without a stop in the middle."""
    joined: list[Turn] = []
    for pan, tilt, seconds in turns:
        if joined and joined[-1][:2] == (pan, tilt):
            joined[-1] = (pan, tilt, joined[-1][2] + seconds)
        else:
            joined.append((pan, tilt, seconds))
    return joined


class Idle:
    def __init__(self, now: float, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self._quiet_since, self._share = now, self._rng.random()
        self._last: list[Turn] | None = None

    def busy(self, now: float) -> None:
        """Something is going on, so the wait starts again."""
        self._quiet_since, self._share = now, self._rng.random()

    def due(self, now: float, mood: str, every: float = USUAL) -> bool:
        shortest, longest = STYLES[mood].idle
        wait = (shortest + self._share * (longest - shortest)) * every / USUAL
        return now - self._quiet_since >= max(wait, STILL_GAP)

    def pick(self, mood: str, watching: bool, end: int = 0) -> list[Turn]:
        """A movement for this mood; only a tilt while it watches someone, so it keeps them in view. Not the one before, and
        never first towards the `end` of its reach (-1 left, 1 right, 0 when it is not there)."""
        some = NODS_OFF if mood == SLEEPY else TILTS if watching else TILTS + GLANCES + DIAGONALS + SWEEPS
        fresh = [t for t in some if t is not self._last and not (end and t[0][0] * end > 0)] or some
        self._last = self._rng.choice(fresh)
        return self._last

    def play(self, turns: list[Turn], head) -> None:
        """Every time a little different: smaller or bigger, quicker or slower."""
        size, pace = self._rng.uniform(0.7, 1.15), self._rng.uniform(0.9, 1.7)
        for i, (pan, tilt, seconds) in enumerate(flowing(turns)):
            if i:
                time.sleep(HOLD_SECONDS * self._rng.uniform(0.6, 2.0))
            head.glide(pan, tilt, seconds * size, over=pace)
