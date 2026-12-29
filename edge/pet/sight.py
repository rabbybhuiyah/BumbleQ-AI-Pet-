"""What Bumble Q makes of what it sees: where people are, and what is new in view."""
from __future__ import annotations

FORGET_SECONDS = 600.0  # after this long out of view, a thing is new again
NEAR = 0.6  # share of the picture's height a person fills when close by


def where(people: list[list[float]]) -> str:
    """Where the nearest person is, in words, from boxes in 0..1; empty when nobody is there."""
    if not people:
        return ""
    x1, y1, x2, y2 = max(people, key=lambda p: (p[2] - p[0]) * (p[3] - p[1]))
    middle = (x1 + x2) / 2
    side = "to your left" if middle < 1 / 3 else "to your right" if middle > 2 / 3 else "in front of you"
    return f"{side}, {'close by' if y2 - y1 >= NEAR else 'further away'}"


class Novelty:
    """Notices kinds of things that were not in view lately. One look alone may be a false detection."""

    def __init__(self) -> None:
        self._last: dict[str, float] = {}
        self._before: set[str] = set()

    def new(self, objects: list[str], now: float) -> list[str]:
        seen = set(objects)
        sure, self._before = seen & self._before, seen
        fresh = sorted(o for o in sure if now - self._last.get(o, float("-inf")) > FORGET_SECONDS)
        self._last.update(dict.fromkeys(sure, now))
        return fresh
