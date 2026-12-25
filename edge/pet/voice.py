"""Bumble Q's voice: a high, sweet voice from Microsoft Edge's online speech service."""
from __future__ import annotations

import asyncio
import io
import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from .camera import SPEAKER_RATE

# language: (voice, speed, pitch)
VOICES = {"en": ("en-US-AnaNeural", "+5%", "+15Hz"), "bn": ("bn-BD-NabanitaNeural", "+8%", "+45Hz")}


def language(text: str) -> str:
    return "bn" if re.search(r"[\u0980-\u09FF]", text) else "en"


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if re.search(r"\w", s)]


def pieces(text: str) -> Iterator[np.ndarray]:
    """The text as audio, sentence by sentence. All are fetched at once, so the first is ready soonest."""
    pool = ThreadPoolExecutor(4)
    jobs = [pool.submit(speak, s) for s in sentences(text)]
    pool.shutdown(wait=False)
    return (job.result() for job in jobs)


def speak(text: str) -> np.ndarray:
    """The text as audio for the camera's speaker."""
    import edge_tts

    async def fetch() -> bytes:
        voice, rate, pitch = VOICES[language(text)]
        stream = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).stream()
        return b"".join([part["data"] async for part in stream if part["type"] == "audio"])

    return decode(asyncio.run(fetch()))


def decode(audio: bytes) -> np.ndarray:
    import av

    with av.open(io.BytesIO(audio)) as file:
        resample = av.AudioResampler(format="s16", layout="mono", rate=SPEAKER_RATE).resample
        parts = [f.to_ndarray().ravel() for frame in file.decode(audio=0) for f in resample(frame)]
        parts += [f.to_ndarray().ravel() for f in resample(None)]
    return np.concatenate(parts).astype(np.int16)
