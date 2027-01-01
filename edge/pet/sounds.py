"""Bumble Q's own little sounds, made here from gliding notes."""
from __future__ import annotations

import numpy as np

from .camera import SPEAKER_RATE

LOUDNESS = 9000
# Each note: from Hz, to Hz, seconds. 0 Hz is a pause.
SOUNDS = {
    "touch": [(700, 1500, 0.09), (0, 0, 0.03), (900, 1800, 0.09), (0, 0, 0.03), (1500, 1000, 0.12)],
    "hello": [(600, 900, 0.10), (0, 0, 0.03), (900, 1400, 0.14)],
    "ring": [(880, 880, 0.08), (1109, 1109, 0.08), (1319, 1319, 0.14), (0, 0, 0.12), (1109, 1109, 0.08), (1319, 1319, 0.08), (1760, 1700, 0.2)],
    "busy": [(425, 425, 0.18), (0, 0, 0.14), (425, 425, 0.18), (0, 0, 0.14), (425, 425, 0.18)],
    "huff": [(420, 300, 0.12), (0, 0, 0.05), (380, 180, 0.28)],
    "dance": [(523, 523, 0.12), (659, 659, 0.12), (784, 784, 0.12), (1047, 1047, 0.2), (0, 0, 0.05), (784, 1047, 0.25)],
    "yawn": [(500, 750, 0.25), (750, 260, 0.55)],
}


def sound(name: str) -> np.ndarray:
    """The sound as 16-bit audio for the camera's speaker."""
    if name == "cry":
        return _cry()
    return np.concatenate([_note(*note) for note in SOUNDS[name]])


def _cry() -> np.ndarray:
    """A baby crying: wails that rise and fall, with a sob for breath before each."""
    parts = []
    for top, seconds in ((560, 0.75), (610, 0.95), (520, 1.1)):
        parts += [_sob(), _wail(top, seconds)]
    return np.concatenate(parts)


def _wail(top: float, seconds: float) -> np.ndarray:
    n = int(seconds * SPEAKER_RATE)
    t = np.arange(n) / SPEAKER_RATE
    pitch = np.interp(t / seconds, (0, 0.2, 0.6, 1), (0.68 * top, top, 0.93 * top, 0.6 * top))
    pitch *= 1 + 0.025 * np.sin(2 * np.pi * 7 * t)  # the quiver in the voice
    phase = 2 * np.pi * np.cumsum(pitch) / SPEAKER_RATE
    # The overtones of an open mouth ("aah") are strongest near 1100 and 2800 Hz.
    wave = np.zeros(n)
    for k in range(1, 7):
        at = k * pitch
        weight = 0.35 / k + np.exp(-(((at - 1100) / 450) ** 2)) + 0.5 * np.exp(-(((at - 2800) / 500) ** 2))
        wave += np.where(at < 3700, weight, 0) * np.sin(k * phase)
    wave *= np.interp(t / seconds, (0, 0.1, 0.7, 1), (0, 1, 0.85, 0)) * (1 - 0.2 * np.sin(2 * np.pi * 11 * t) ** 2)
    return (wave / np.abs(wave).max() * 1.4 * LOUDNESS).astype(np.int16)


def _sob() -> np.ndarray:
    n = int(0.16 * SPEAKER_RATE)
    breath = np.random.default_rng(1).standard_normal(n) * np.sin(np.linspace(0, np.pi, n)) ** 2
    return np.concatenate([(breath * 0.09 * LOUDNESS).astype(np.int16), np.zeros(int(0.05 * SPEAKER_RATE), np.int16)])


def _note(start: float, end: float, seconds: float) -> np.ndarray:
    n = int(seconds * SPEAKER_RATE)
    if not start:
        return np.zeros(n, np.int16)
    phase = 2 * np.pi * np.cumsum(np.linspace(start, end, n)) / SPEAKER_RATE
    fade = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (0.01 * SPEAKER_RATE))  # no clicks
    return (np.sin(phase) * fade * LOUDNESS).astype(np.int16)
