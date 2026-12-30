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
from typing import NamedTuple

import numpy as np

log = logging.getLogger("ears")
RATE = 16000
GATHER = 0.7  # seconds of listening after a tap for the next one


class Tapped(NamedTuple):
    """Taps on the head in quick succession."""
    count: int
    ago: float = 0.0  # seconds since the first of them


TAP = Tapped(1)
VOICE = 0.02  # loudness of someone speaking near the camera
WHISPER = "dropbox-dash/faster-whisper-large-v3-turbo"  # English, and telling the languages apart
BANGLA = "OmiKhan/bangla-asr-whisper-medium-ct2"
BANGLA_REVISION = "4dec732bf32206b26fa72f13600e1c11e1ec2ad0"
ENGLISH_FROM = 0.5
ENGLISH_MAYBE = 0.1  # from here up to ENGLISH_FROM, both languages are tried
SURE_ENGLISH = -0.7  # how sure the English words must be then
CLEARLY = 0.1  # and how much surer than the Bangla ones
GUESS = -1.2  # words the recogniser is less sure of than this were made up from noise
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
    FAINT = 0.2  # times as loud as usual: more likely a hum or a rustle than a word
    UNKNOWN = 0.12  # what counts as one before it has heard anyone talk

    def __init__(self) -> None:
        self._usual: deque[float] = deque(maxlen=20)
        self.heard, self.usual = 0.0, 0.0  # how loud the last phrase was, and phrases before it

    def faint(self) -> bool:
        """Whether the last phrase was far softer than anyone usually talks here."""
        return 0 < self.heard < self.FAINT * self.usual

    def shouted(self, phrase) -> bool:
        if not isinstance(phrase, np.ndarray) or len(phrase) < RATE // 10:
            self.heard = 0.0
            return False
        step = RATE // 20
        parts = phrase[:len(phrase) // step * step].reshape(-1, step)
        level = float(np.percentile(np.sqrt(np.mean(parts ** 2, axis=1)), 80))  # its loud parts, not the silence around
        usual = float(np.median(self._usual)) if len(self._usual) >= 3 else self.UNKNOWN / self.SHOUT
        self.heard, self.usual = level, usual
        shout = level >= max(self.FLOOR, self.SHOUT * usual)
        log.info("loudness %.3f, usual %.3f%s", level, usual, ", a shout" if shout else "")
        self._usual.append(min(level, self.SHOUT * usual) if len(self._usual) >= 3 else level)  # shouting must not become usual at once
        return shout


_FILLERS = re.compile(r"(?:hey|oi|ওই|এই|আরে|হে)", re.I)  # "hello" or "hi" alone is worth an answer


def only_name(text: str) -> bool:
    """Whether someone called its name and said nothing else (so it can notice at once)."""
    words = [w for w in re.findall(r"[^\W_]+", text) if not _FILLERS.fullmatch(w)]
    return called(text) and len(words) <= 2


LEFTOVER_SECONDS = 3.0  # after it stops speaking, how long scraps of its own voice may still arrive
_WORD = re.compile(r"[^\W_](?:[^\W_]|[\u0980-\u09ff\u200c\u200d])*")  # Bangla vowel signs belong to their word
_QUICK = {"yes", "yeah", "yep", "no", "nope", "stop", "ok", "okay", "wait", "hey", "hi", "hello", "what", "why", "sorry", "please",
          "thanks", "হ্যাঁ", "হ্যা", "হা", "জি", "জ্বি", "না", "থামো", "থাম", "চুপ", "ঠিক", "আচ্ছা", "হ্যালো", "কি", "কী", "কেন", "সরি"}


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def echo(heard: str, said: str, since: float = float("inf")) -> bool:
    """Whether what was heard is the pet's own last words, coming back late from the microphone.

    It must also end like something the pet said: "my word is turtle" after the pet's own "my word is elephant"
    is a player's turn, not an echo. In the first moments after it stopped speaking (`since` seconds ago), a scrap of
    one or two of its last words counts too, and so does its English misheard as Bangla. What people say
    quickly ("yes", "stop", its name) always gets through.
    """
    words, own = _words(heard), _words(said)
    if len(words) > 1 and words[0] in _QUICK and words[:2] not in [own[at:at + 2] for at in range(len(own))]:
        return False  # "yes, you may" answers its question, even when it used all these words itself
    if (len(words) >= 3 and sum(w in set(own) for w in words) >= 0.7 * len(words)
            and any(SequenceMatcher(None, words[-1], w).ratio() >= 0.7 for w in own)):
        return True
    if since > LEFTOVER_SECONDS or not words or not own or called(heard) or all(w in _QUICK for w in words):
        return False
    tail = own[-10:]
    if re.search(r"[\u0980-\u09ff]", heard):
        return _sounds_like(words, tail)
    if len(words) > 4 or _offered(words, said):
        return False
    return any(all(SequenceMatcher(None, w, t).ratio() >= 0.75 for w, t in zip(words, tail[at:]))
               for at in range(len(tail) - len(words) + 1))


def _offered(words: list[str], said: str) -> bool:
    """Whether the words pick one of the things it asked about: "tea" after "do you like tea or coffee?"."""
    question = re.findall(r"[^.!?]*\?", said)
    parts = re.split(r"\bor\b", question[-1].lower()) if question else []
    return len(parts) > 1 and any(words == near for part, after in zip(parts, parts[1:])
                                  for near in (_words(part)[-len(words):], _words(after)[:len(words)]))


# Rough sounds, to compare Bangla letters with English spelling: only the consonants, alike ones as one.
_BN = {**dict.fromkeys("কখ", "k"), **dict.fromkeys("গঘ", "g"), **dict.fromkeys("চছ", "c"), **dict.fromkeys("জঝয", "j"),
       **dict.fromkeys("টঠতথৎ", "t"), **dict.fromkeys("ডঢদধ", "d"), **dict.fromkeys("ণনঙঞং", "n"), **dict.fromkeys("পফ", "p"),
       **dict.fromkeys("বভ", "b"), "ম": "m", "র": "r", "ড়": "r", "ঢ়": "r", "ল": "l", **dict.fromkeys("শষস", "s"), "হ": "h"}


def _sound_bn(word: str) -> str:
    word = re.sub("হো?[\u09cdয়]*য়া|ও(?:য়|য়)", "w", word.replace("য\u09bc", "য়").replace("ড\u09bc", "ড়"))
    word = re.sub("^উ(?=[ইআএ])|^হো", lambda m: "w" if m[0] == "উ" else "h", word)
    sound = "".join(_BN.get(c, c if c == "w" else "") for c in word)
    return re.sub(r"(.)\1+", r"\1", sound)


def _sound_en(word: str) -> str:
    word = re.sub(r"wh", "w", word)
    word = re.sub(r"igh|gh", "", word)
    for a, b in (("sh", "s"), ("ch", "c"), ("th", "t"), ("ph", "p"), ("ck", "k"), ("qu", "kw"), ("x", "ks")):
        word = word.replace(a, b)
    word = word.translate(str.maketrans("fvzq", "pbjk"))
    word = re.sub(r"c(?![eiy])", "k", word) if "ch" not in word else word
    sound = "".join(c for c in word if c in "bcdghjklmnprstw")
    sound = re.sub(r"(?<=.)w$", "", sound)  # "how", "now": the w is not heard
    return re.sub(r"(.)\1+", r"\1", sound)


def _sounds_like(words: list[str], tail: list[str]) -> bool:
    """Whether Bangla words are really its own English, written down by the wrong recogniser."""
    heard = "".join(map(_sound_bn, words))
    if len(heard) < 3:  # too little to tell, and a wrong guess would silence a person
        return False
    sounds = [_sound_en(w) for w in tail]
    return any(SequenceMatcher(None, heard, "".join(sounds[at:end])).ratio() >= 0.8
               for at in range(len(sounds)) for end in range(at + 2, len(sounds) + 1))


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
    """Hears with the camera's microphone, or with a better one elsewhere (`mic`, see PET_MIC in pet.config).
    A tap on the head is only heard on the camera itself, so then both stay open."""

    def __init__(self, source: str, private: Callable[[], bool] = lambda: False, mic: str = "") -> None:
        self._private = private  # privacy mode: the microphone stays closed
        self._source, self._mic = source, mic
        self._knocks: queue.Queue[np.ndarray | None] = queue.Queue() if mic else None
        self._blocks: queue.Queue[np.ndarray | None] = queue.Queue()  # None where it was deaf
        self._loud_since: float | None = None
        self._phrases, self._taps = Phrases(), Taps()
        self._deaf = (0.0, 0.0)  # from, until
        self._run, self._run_for, self._since_tap = 0, 0.0, 0.0  # taps in a row, seconds since the first and the last
        threading.Thread(target=self._listen, daemon=True).start()
        if mic:
            threading.Thread(target=self._listen, args=(True,), daemon=True).start()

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

    def _count(self, block: np.ndarray | None) -> Tapped | None:
        """Counts taps in the sound itself, so it does not matter how late it is looked at."""
        seconds = 0.0 if block is None else len(block) / RATE
        if block is None:
            self._taps.reset()
        elif self._taps.feed(block):
            self._run += 1
            self._run_for += seconds
            self._since_tap = 0.0
            return None
        if not self._run:
            return None
        self._run_for, self._since_tap = self._run_for + seconds, self._since_tap + seconds
        if block is not None and self._since_tap < GATHER:
            return None
        run, self._run = Tapped(self._run, self._run_for), 0
        self._run_for = 0.0
        return run

    def phrases(self) -> Iterator[np.ndarray | Tapped | None]:
        """Each phrase as it ends, Tapped for taps on the head once no more follow, and None about once a second in between."""
        tick = time.monotonic()
        while True:
            if time.monotonic() - tick >= 1.0:
                tick = time.monotonic()
                yield None
            while self._mic and not self._knocks.empty():
                if (tapped := self._count(self._knocks.get())) is not None:
                    yield tapped
            try:
                block = self._blocks.get(timeout=1.0)
            except queue.Empty:
                continue
            if not self._mic and (tapped := self._count(block)) is not None:
                yield tapped
            if block is None:
                self._phrases.reset()
                continue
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

    def _knocked(self, block: np.ndarray) -> None:
        self._knocks.put(None if self._deaf[0] <= time.monotonic() < self._deaf[1] else block)

    def _listen(self, knocks: bool = False) -> None:
        """Reads the microphone; with `knocks`, the camera's own one, only for taps."""
        import av

        source, take = (self._source, self._knocked) if knocks else (self._mic or self._source, self._heard)
        options = {"fflags": "nobuffer"}
        if source.startswith("rtsp"):
            options.update(rtsp_transport="tcp", allowed_media_types="audio")

        while True:
            if self._private():
                if not knocks:
                    self._loud_since = None
                time.sleep(1)
                continue
            try:
                with av.open(source, timeout=10, options=options) as stream:
                    to_mono = av.AudioResampler(format="flt", layout="mono", rate=RATE)
                    for frame in stream.decode(audio=0):
                        if self._private():
                            (self._knocks if knocks else self._blocks).put(None)  # forget a sentence it was in the middle of
                            break
                        for f in to_mono.resample(frame):
                            take(f.to_ndarray().ravel())
            except (av.error.FFmpegError, OSError) as exc:
                log.warning("%s lost (%s), reconnecting", "microphone for taps" if knocks else "microphone", type(exc).__name__)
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
        english = chances.get("en", 0.0)
        if english >= ENGLISH_FROM:
            return self._write(audio, "en")[0]
        text, sure = self._write(audio, "bn")
        if english >= ENGLISH_MAYBE:  # a doubtful one is written down both ways, and the surer one counts
            other, surer = self._write(audio, "en")
            log.info("English or Bangla? %.2f: %r (%.2f) or %r (%.2f)", english, other, surer, text, sure)
            if other and surer >= max(sure + CLEARLY, SURE_ENGLISH):
                return other
        return text

    def _write(self, audio: np.ndarray, language: str) -> tuple[str, float]:
        """The words in one language, and how sure the model is of them (0 is certain, below -1 is a guess)."""
        segments, _ = self._models[language].transcribe(audio, language=language, vad_filter=True, beam_size=5,
                                                        **HINTS[language], condition_on_previous_text=False)
        kept = [s for s in segments if s.no_speech_prob < 0.6 and s.avg_logprob >= GUESS]
        text = re.sub(r"^[0০]{2,}", "", " ".join(s.text.strip() for s in kept))  # zeros stand for unclear beginnings
        text = re.sub(r"(?<![\u0980-\u09ff])[\u09be-\u09cd\u09d7]+", "", text).strip()  # a vowel sign without its letter
        return text, min((s.avg_logprob for s in kept), default=float("-inf"))
