"""Bumble Q's ears: the camera's microphone, cut into phrases and turned into text locally."""
from __future__ import annotations

import logging
import os
import queue
import re
import sysconfig
import threading
import time
from collections import deque
from collections.abc import Iterator
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

log = logging.getLogger("ears")
RATE = 16000
TAP = "tap"
WHISPER = "dropbox-dash/faster-whisper-large-v3-turbo"  # English, and telling the languages apart
BANGLA = "OmiKhan/bangla-asr-whisper-medium-ct2"
BANGLA_REVISION = "4dec732bf32206b26fa72f13600e1c11e1ec2ad0"
ENGLISH_FROM = 0.5
HINTS = {"en": {"hotwords": "Bumble Q"}, "bn": {}}  # a hint makes the Bangla model write stray zeros
_NAME = re.compile(r"\bbumb|\bbamb(?!oo)|[বভ]াম্?[বভ]|[বভ]াম\S*\s+(?:কিউ|কি|কে|খি|খে|খিউ)(?![\u0980-\u09ff])", re.I)

_QUIET = re.compile(r"\b(?:stop|be quiet|shut up|go to sleep|good ?night|(?:turn|switch) off|off completely)\b|থামো|থাম|চুপ|ঘুমাও|বন্ধ (?:হ|কর)", re.I)


def called(text: str) -> bool:
    """Whether someone said "Bumble Q" or "Bumblebee", allowing for near misses in recognition."""
    return bool(_NAME.search(text))


def wants_quiet(text: str) -> bool:
    """Whether a short phrase tells the pet to stop talking or go to sleep."""
    return len(text.split()) <= 6 and bool(_QUIET.search(text))


def echo(heard: str, said: str) -> bool:
    """Whether what was heard is mostly the pet's own last words, coming back late from the microphone.

    It must also end like something the pet said: "my word is turtle" after the pet's own "my word is elephant"
    is a player's turn, not an echo.
    """
    words, own = re.findall(r"[^\W_]+", heard.lower()), set(re.findall(r"[^\W_]+", said.lower()))
    return (len(words) >= 3 and sum(w in own for w in words) >= 0.7 * len(words)
            and any(SequenceMatcher(None, words[-1], w).ratio() >= 0.7 for w in own))


class Phrases:
    """Cuts a stream of audio blocks into phrases, by loudness above the room's own noise."""

    START_BLOCKS = 3
    SILENCE = 0.6  # seconds that end a phrase
    LONGEST = 15.0

    def __init__(self) -> None:
        self._floor = 0.003
        self.reset()

    def reset(self) -> None:
        self._before: deque[np.ndarray] = deque(maxlen=8)
        self._phrase: list[np.ndarray] = []
        self._loud = 0
        self._quiet = 0.0

    def feed(self, block: np.ndarray) -> np.ndarray | None:
        rms = float(np.sqrt(np.mean(block ** 2)))
        loud = rms > max(3 * self._floor, 0.008)
        if not self._phrase:
            self._before.append(block)
            self._loud = self._loud + 1 if loud else 0
            if not loud:
                self._floor = 0.95 * self._floor + 0.05 * rms
            if self._loud >= self.START_BLOCKS:
                self._phrase, self._quiet = list(self._before), 0.0
            return None
        self._phrase.append(block)
        self._quiet = 0.0 if loud else self._quiet + len(block) / RATE
        if self._quiet < self.SILENCE and sum(map(len, self._phrase)) < self.LONGEST * RATE:
            return None
        phrase = np.concatenate(self._phrase)
        self.reset()
        return phrase


class Taps:
    """Notices a tap on the pet's head: one short, loud knock with quiet before and after it.

    Speech lasts longer, but a clap or a door close by can sound the same.
    """

    PEAK = 0.22
    QUIET = 0.02  # loudness of the quiet around the knock
    BEFORE, AFTER = 3, 2  # blocks of quiet needed around it, short enough for several taps in a row
    LONGEST = 2  # blocks

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._before = self._after = self._knock = 0
        self._peak = 0.0

    def feed(self, block: np.ndarray) -> bool:
        quiet = float(np.sqrt(np.mean(block ** 2))) < self.QUIET
        if not self._knock:
            if quiet:
                self._before += 1
            elif self._before >= self.BEFORE:
                self._knock, self._after, self._peak = 1, 0, float(np.abs(block).max())
            else:
                self._before = 0
            return False
        if quiet:
            self._after += 1
            if self._after < self.AFTER:
                return False
            tapped = self._peak >= self.PEAK
            self.reset()
            self._before = self.AFTER
            return tapped
        self._knock, self._peak = self._knock + 1, max(self._peak, float(np.abs(block).max()))
        if self._after or self._knock > self.LONGEST:
            self.reset()
        return False


class Ears:
    def __init__(self, source: str) -> None:
        self._source = source
        self._blocks: queue.Queue[np.ndarray] = queue.Queue()
        self._phrases, self._taps = Phrases(), Taps()
        self._muted_until = 0.0
        threading.Thread(target=self._listen, daemon=True).start()

    def mute(self, seconds: float) -> None:
        """Ignores the microphone for a while, so the pet does not hear itself."""
        self._muted_until = time.monotonic() + seconds

    def phrases(self) -> Iterator[np.ndarray | str | None]:
        """Each phrase as it ends, TAP for a tap on the head, and None about once a second in between."""
        tick = time.monotonic()
        while True:
            if time.monotonic() - tick >= 1.0:
                tick = time.monotonic()
                yield None
            try:
                block = self._blocks.get(timeout=1.0)
            except queue.Empty:
                continue
            if time.monotonic() < self._muted_until:
                self._phrases.reset()
                self._taps.reset()
                continue
            if self._taps.feed(block):
                yield TAP
            phrase = self._phrases.feed(block)
            if phrase is not None:
                yield phrase

    def _listen(self) -> None:
        import av

        while True:
            try:
                with av.open(self._source, timeout=10, options={
                        "rtsp_transport": "tcp", "allowed_media_types": "audio", "fflags": "nobuffer"}) as stream:
                    to_mono = av.AudioResampler(format="flt", layout="mono", rate=RATE)
                    for frame in stream.decode(audio=0):
                        for f in to_mono.resample(frame):
                            self._blocks.put(f.to_ndarray().ravel())
            except (av.error.FFmpegError, OSError) as exc:
                log.warning("microphone lost (%s), reconnecting", type(exc).__name__)
            time.sleep(2)


class Transcriber:
    def __init__(self, device: str = "auto") -> None:
        if os.name == "nt":  # the pip-installed NVIDIA libraries are not on Windows' search path
            for folder in Path(sysconfig.get_path("purelib")).glob("nvidia/*/bin"):
                os.environ["PATH"] = f"{folder}{os.pathsep}{os.environ['PATH']}"
        from faster_whisper import WhisperModel

        self._model = WhisperModel(WHISPER, device=device, compute_type="int8")
        bangla = WhisperModel(BANGLA, device=device, compute_type="int8", revision=BANGLA_REVISION)
        self._models = {"en": self._model, "bn": bangla}
        noise = np.random.default_rng(0).standard_normal(RATE).astype(np.float32) * 0.01
        for language, model in self._models.items():  # the first run is slow
            list(model.transcribe(noise, language=language)[0])

    def text(self, audio: np.ndarray) -> str:
        _, _, chances = self._model.detect_language(audio)
        chances = dict(chances)
        # Bangla is often taken for a neighbouring language, so whatever is not clearly English is Bangla.
        language = "en" if chances.get("en", 0.0) >= ENGLISH_FROM else "bn"
        segments, _ = self._models[language].transcribe(audio, language=language, vad_filter=True, beam_size=5,
                                             **HINTS[language],
                                             condition_on_previous_text=False)
        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.6)
        return re.sub(r"^[0০]{2,}", "", text).strip()  # the Bangla model writes zeros for unclear beginnings
