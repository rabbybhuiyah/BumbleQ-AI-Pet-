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
from collections.abc import Callable, Iterator
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np

log = logging.getLogger("ears")
RATE = 16000
TAP = "tap"
VOICE = 0.02  # loudness of someone speaking near the camera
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


_SCOLD = re.compile(
    r"\bbad (?:boy|robot|dog|bee|bumble\w*)|\bnaughty\b|\bstupid\b|\bidiot\b|\bshut up\b|\bstop (?:it|that|crying)\b|\bhow dare you\b"
    r"|\byou(?:'re| are)(?: \w+)? (?:bad|dumb|useless|annoying|terrible)\b|\bi(?:'m| am)(?: \w+)? (?:angry|mad)\b"
    r"|\bwhat(?:'s| is) wrong with you\b|\bdon'?t (?:ever )?do that\b|\bno\W+no\b"
    r"|বোকা|গাধা|দুষ্টু|বেয়াদব|বেয়াদব|ফাজিল|পাজি|বদমাশ|বদমাইশ|চুপ কর|একদম চুপ|খারাপ (?:ছেলে|রোবট|বাচ্চা)|তুমি (?:খুব |অনেক )?খারাপ"
    r"|রাগ (?:কর|হ)|মাইর|কথা শো(?:ন|নো) না", re.I)
_COMFORT = re.compile(
    r"\bsorry\b|\bgood (?:boy|robot|bee|bumble\w*)|\bi love you\b|\b(?:don'?t|do not|stop) cry|\bit(?:'s| is) (?:ok|okay|all right|alright)\b"
    r"|\bnot (?:bad|stupid|angry|mad)\b|\bproud of you\b"
    r"|সরি|স্যরি|দুঃখিত|মাফ কর|কাঁদে না|কেঁদো না|কাঁদিস না|কান্না ক\S* না|ভালো (?:ছেলে|রোবট|বাচ্চা)|ভালোবাসি|আদর|লক্ষ্মী|সোনা", re.I)


def scolding(text: str) -> bool:
    """Whether the words tell the pet off. Said calmly they do no harm; see Loudness."""
    return bool(_SCOLD.search(text))


def comforting(text: str) -> bool:
    """Whether the words are kind, or say sorry."""
    return bool(_COMFORT.search(text))


class Loudness:
    """Tells a shout from talking by comparing with how loud the last phrases were, since every room and
    camera is different."""

    SHOUT = 1.6  # times as loud as usual
    FLOOR = 0.04  # never a shout below this
    UNKNOWN = 0.12  # what counts as one before it has heard anyone talk

    def __init__(self) -> None:
        self._usual: deque[float] = deque(maxlen=20)

    def shouted(self, phrase) -> bool:
        if not isinstance(phrase, np.ndarray) or len(phrase) < RATE // 10:
            return False
        step = RATE // 20
        parts = phrase[:len(phrase) // step * step].reshape(-1, step)
        level = float(np.percentile(np.sqrt(np.mean(parts ** 2, axis=1)), 80))  # its loud parts, not the silence around
        usual = float(np.median(self._usual)) if len(self._usual) >= 3 else self.UNKNOWN / self.SHOUT
        shout = level >= max(self.FLOOR, self.SHOUT * usual)
        log.info("loudness %.3f, usual %.3f%s", level, usual, ", a shout" if shout else "")
        self._usual.append(min(level, self.SHOUT * usual) if len(self._usual) >= 3 else level)  # shouting must not become usual at once
        return shout


_FILLERS = re.compile(r"(?:hey|oi|ওই|এই|আরে|হে)", re.I)  # "hello" or "hi" alone is worth an answer


def only_name(text: str) -> bool:
    """Whether someone called its name and said nothing else (so it can notice at once)."""
    words = [w for w in re.findall(r"[^\W_]+", text) if not _FILLERS.fullmatch(w)]
    return called(text) and len(words) <= 2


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
    SILENCE = 0.5  # seconds that end a phrase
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
    def __init__(self, source: str, private: Callable[[], bool] = lambda: False) -> None:
        self._private = private  # privacy mode: the microphone stays closed
        self._source = source
        self._blocks: queue.Queue[np.ndarray | None] = queue.Queue()  # None where it was deaf
        self._loud_since: float | None = None
        self._phrases, self._taps = Phrases(), Taps()
        self._deaf = (0.0, 0.0)  # from, until
        threading.Thread(target=self._listen, daemon=True).start()

    def deafen(self) -> None:
        """Ignores what the microphone hears from now on, so the pet does not hear itself."""
        self._deaf = (time.monotonic(), float("inf"))

    def listen(self, after: float = 0.0) -> None:
        """Hears again, that many seconds from now. What was said before deafen() is not lost."""
        self._deaf = (self._deaf[0], time.monotonic() + after)

    def voice_now(self) -> bool:
        """Whether someone seems to be speaking at this moment."""
        since = self._loud_since
        return since is not None and time.monotonic() - since >= 0.25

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
            if block is None:
                self._phrases.reset()
                self._taps.reset()
                continue
            if self._taps.feed(block):
                yield TAP
            phrase = self._phrases.feed(block)
            if phrase is not None:
                yield phrase

    def _heard(self, block: np.ndarray) -> None:
        now = time.monotonic()
        if self._deaf[0] <= now < self._deaf[1]:
            self._loud_since = None
            self._blocks.put(None)
            return
        if float(np.sqrt(np.mean(block ** 2))) < VOICE:
            self._loud_since = None
        elif self._loud_since is None:
            self._loud_since = now
        self._blocks.put(block)

    def _listen(self) -> None:
        import av

        while True:
            if self._private():
                self._loud_since = None
                time.sleep(1)
                continue
            try:
                with av.open(self._source, timeout=10, options={
                        "rtsp_transport": "tcp", "allowed_media_types": "audio", "fflags": "nobuffer"}) as stream:
                    to_mono = av.AudioResampler(format="flt", layout="mono", rate=RATE)
                    for frame in stream.decode(audio=0):
                        if self._private():
                            self._blocks.put(None)  # forget a sentence it was in the middle of
                            break
                        for f in to_mono.resample(frame):
                            self._heard(f.to_ndarray().ravel())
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
