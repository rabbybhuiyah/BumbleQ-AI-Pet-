"""Bumble Q's own little sounds, made here from gliding notes."""
from __future__ import annotations

import numpy as np

from .camera import SPEAKER_RATE

LOUDNESS = 9000
# Each note: from Hz, to Hz, seconds. 0 Hz is a pause.
SOUNDS = {
    "touch": [(700, 1500, 0.09), (0, 0, 0.03), (900, 1800, 0.09), (0, 0, 0.03), (1500, 1000, 0.12)],
    "hello": [(600, 900, 0.10), (0, 0, 0.03), (900, 1400, 0.14)],
    "yawn": [(500, 750, 0.25), (750, 260, 0.55)],
}


def sound(name: str) -> np.ndarray:
    """The sound as 16-bit audio for the camera's speaker."""
    return np.concatenate([_note(*note) for note in SOUNDS[name]])


def _note(start: float, end: float, seconds: float) -> np.ndarray:
    n = int(seconds * SPEAKER_RATE)
    if not start:
        return np.zeros(n, np.int16)
    phase = 2 * np.pi * np.cumsum(np.linspace(start, end, n)) / SPEAKER_RATE
    fade = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (0.01 * SPEAKER_RATE))  # no clicks
    return (np.sin(phase) * fade * LOUDNESS).astype(np.int16)
