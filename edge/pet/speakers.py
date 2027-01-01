"""Who is talking: tells voices apart by their sound, on this computer.

A voice without a name gets a number ("Voice 2") and is forgotten when the pet stops. Someone who allowed it is known by
name after a restart too (see pet.people). The voice prints never leave this computer; only the name goes with the words.
"""
from __future__ import annotations

import re
from collections.abc import Callable

import numpy as np

from .ears import RATE, called

REPO = "csukuangfj/speaker-embedding-models"
MODEL = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"  # 28 MB
REVISION = "7829dca2f727a909e19d85983779c16db91a8f98"
UNSURE = "Unclear voice"
# Cosine likeness, measured on 24 LibriSpeech speakers: 0.5 s of the same voice scores 0.42 in the middle and
# 0.26 at the 5th percentile, 2 s scores 0.62 and 0.43; different voices stay under 0.30 in 95 % of cases and
# under 0.39 in 99 %. So a long phrase needs more likeness than a single word to count as a known voice.
SAME, SAME_LONG = 0.30, 0.40
LONG = 2.0  # seconds of speech
MARGIN = 0.06  # how much more it must be like one voice than like the next
SHORTEST = 0.35  # seconds of speech needed to recognise a voice
TO_LEARN = 1.0  # seconds of speech needed to learn a new voice, or more about a known one
MOST = 8  # voices without a lasting name kept
KNOWN_WEIGHT = 5.0  # a print from an earlier day counts as much as this many new phrases

_NAMED = re.compile(r"\b[Mm]y name(?: is|'s|’s) ([A-Z][a-z]+)\b")
_I_AM = re.compile(r"\bI(?: am|'m|’m) ([A-Z][a-z]+)(?=\s*(?:[.!,]|$))")
_NAMED_BN = re.compile(r"আমার নাম (?:হলো |হচ্ছে )?([\u0980-\u09ff]+)")
_NOT_NAMES = {"কি", "কী", "কে", "জানো", "জানেন", "বলো", "বলতে", "মনে", "না"}


def introduced(text: str) -> str | None:
    """The name in "my name is ...", if someone introduces themselves."""
    for sentence in re.findall(r"[^.!?।]+[.!?।]?", text):
        found = _NAMED.search(sentence) or _I_AM.search(sentence) or _NAMED_BN.search(sentence)
        if found and not sentence.endswith("?") and found[1] not in _NOT_NAMES and not called(found[1]):
            return found[1]
    return None


def speech(audio: np.ndarray) -> np.ndarray:
    """The audio without its quiet parts."""
    size = RATE // 40
    blocks = audio[:len(audio) // size * size].reshape(-1, size)
    if not len(blocks):
        return audio[:0]
    loudness = np.sqrt(np.mean(blocks ** 2, axis=1))
    return blocks[loudness > max(0.1 * np.percentile(loudness, 95), 1e-4)].ravel()


class Voices:
    def __init__(self, embed: Callable[[np.ndarray], np.ndarray] | None = None, known: dict[str, np.ndarray] | None = None) -> None:
        self._embed = embed or _model()
        self._prints: dict[int, np.ndarray] = {}  # voice number: sum of its embeddings, longest unheard first
        self._names: dict[int, str] = {}
        self._kept: set[int] = set()  # people it may remember: a chance word does not rename them
        self._count = 0
        for name, print_ in (known or {}).items():
            self._count += 1
            self._prints[self._count], self._names[self._count] = print_ * KNOWN_WEIGHT, name
            self._kept.add(self._count)

    def who(self, audio: np.ndarray, text: str) -> str:
        """A label for the voice in a phrase, or UNSURE: a wrong name is worse than none."""
        audio = speech(audio)
        seconds = len(audio) / RATE
        if seconds < SHORTEST:
            return UNSURE
        heard = self._embed(audio)
        number = self._match(heard, seconds)
        if number is None:
            return UNSURE
        known = self._prints.pop(number, np.zeros_like(heard))
        self._prints[number] = known + heard if seconds >= TO_LEARN else known
        name = introduced(text)
        if name and number not in self._kept:
            self._names[number] = name
        return self._label(number)

    def _label(self, number: int) -> str:
        return self._names.get(number) or f"Voice {number}"

    def labels(self) -> dict[str, str]:
        """Which name each numbered voice of this session turned out to have."""
        return {f"Voice {number}": name for number, name in self._names.items()}

    def _number(self, label: str) -> int | None:
        return next((n for n in self._prints if self._label(n) == label), None)

    def named(self, label: str) -> bool:
        """Whether this label is a name, not just a number."""
        number = self._number(label)
        return number is not None and number in self._names

    def name(self, label: str, name: str, keep: bool = False) -> np.ndarray | None:
        """Gives the voice behind a label a name. Returns its print, or None if it does not know that voice."""
        number = self._number(label)
        if number is None:
            return None
        self._names[number] = name
        if keep:
            self._kept.add(number)
        return self._prints[number]

    def forget(self, name: str) -> bool:
        gone = [n for n, known in self._names.items() if known.casefold() == name.casefold()]
        for number in gone:
            self._names.pop(number, None)
            self._prints.pop(number, None)
            self._kept.discard(number)
        return bool(gone)

    def _match(self, heard: np.ndarray, seconds: float) -> int | None:
        likeness = sorted(((float(heard @ p / np.linalg.norm(p)), n) for n, p in self._prints.items()), reverse=True)
        best, number = likeness[0] if likeness else (-1.0, 0)
        second = likeness[1][0] if len(likeness) > 1 else -1.0
        if best >= (SAME_LONG if seconds >= LONG else SAME):
            return number if best - second >= MARGIN else None
        if seconds < TO_LEARN:
            return None
        passing = [n for n in self._prints if n not in self._kept]
        if len(passing) >= MOST:
            # someone passing by, or a video, rather than a player who gave their name
            forgotten = next((n for n in passing if n not in self._names), passing[0])
            del self._prints[forgotten]
            self._names.pop(forgotten, None)
        self._count += 1
        return self._count


def _model() -> Callable[[np.ndarray], np.ndarray]:
    import kaldi_native_fbank as knf
    import onnxruntime
    from huggingface_hub import hf_hub_download

    session = onnxruntime.InferenceSession(hf_hub_download(REPO, MODEL, revision=REVISION),
                                           providers=["CPUExecutionProvider"])
    options = knf.FbankOptions()
    options.frame_opts.dither = 0.0
    options.frame_opts.samp_freq = RATE
    options.mel_opts.num_bins = 80

    def embed(audio: np.ndarray) -> np.ndarray:
        fbank = knf.OnlineFbank(options)
        fbank.accept_waveform(RATE, audio.tolist())
        fbank.input_finished()
        features = np.stack([fbank.get_frame(i) for i in range(fbank.num_frames_ready)])
        features = (features - features.mean(axis=0)).astype(np.float32)
        print_ = session.run(None, {"x": features[None]})[0][0]
        return print_ / np.linalg.norm(print_)

    return embed
