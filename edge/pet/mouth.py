"""The shape of Bumble Q's mouth, taken from the sound of his own voice.

The speaker sends 20 ms of sound at a time. For each of them this says how far the mouth is open and
how wide it is: loud means open, a bright sound ("ee", "s") means wide, a dark one ("oo", "o") round.
The dashboard draws it at once, so his lips follow what he really says, in any language.
"""
from __future__ import annotations

import threading

import numpy as np

QUIET, LOUD = 200.0, 7500.0  # loudness (RMS of 16-bit sound) of a shut and of a wide open mouth; his vowels are about 4000
SPLIT = 1400  # Hz: vowels said with round lips stay mostly below this


def shapes(pcm: np.ndarray, packet: int, rate: int) -> list[tuple[int, int]]:
    """(open, wide), both 0 to 100, for each packet of sound. An unfinished packet at the end counts too."""
    if not len(pcm):
        return []
    parts = np.concatenate((pcm, np.zeros(-len(pcm) % packet, pcm.dtype))).astype(np.float32).reshape(-1, packet)
    loud = np.sqrt((parts ** 2).mean(axis=1))
    opened = np.clip((loud - QUIET) / (LOUD - QUIET), 0, 1) ** 0.8
    power = np.abs(np.fft.rfft(parts * np.hanning(packet), axis=1)) ** 2
    hertz = np.fft.rfftfreq(packet, 1 / rate)
    bright = power[:, hertz >= SPLIT].sum(axis=1) / np.maximum(power[:, hertz >= 150].sum(axis=1), 1)
    wide = np.clip(np.sqrt(bright) * 1.3, 0, 1)
    return [(round(float(o) * 100), round(float(w) * 100) if o > 0 else 0) for o, w in zip(opened, wide)]


class Mouth:
    """Where the speaker leaves the newest shape and the dashboard waits for it."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._now, self._turn = (0, 0), 0

    def show(self, opened: int, wide: int) -> None:
        with self._changed:
            if (opened, wide) != self._now:
                self._now = opened, wide
                self._turn += 1
                self._changed.notify_all()

    def rest(self) -> None:
        self.show(0, 0)

    def wait(self, seen: int, seconds: float) -> tuple[int, tuple[int, int]]:
        """The newest turn and shape, as soon as it is newer than `seen`, or after `seconds`."""
        with self._changed:
            self._changed.wait_for(lambda: self._turn != seen, seconds)
            return self._turn, self._now


mouth = Mouth()  # he has one
