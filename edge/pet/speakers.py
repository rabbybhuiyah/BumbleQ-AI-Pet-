"""Who is talking: tells voices apart by their sound, on this computer.

Voices are numbered as they are first heard and forgotten when the pet stops. The voice
prints never leave this computer; only the label ("Voice 2, Claude") goes with the words.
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
MOST = 8  # voices kept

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
    def __init__(self, embed: Callable[[np.ndarray], np.ndarray] | None = None) -> None:
        self._embed = embed or _model()
        self._prints: dict[int, np.ndarray] = {}  # voice number: sum of its embeddings, longest unheard first
        self._names: dict[int, str] = {}
        self._count = 0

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
        if name:
            self._names[number] = name
        return f"Voice {number}, {self._names[number]}" if number in self._names else f"Voice {number}"

    def _match(self, heard: np.ndarray, seconds: float) -> int | None:
        likeness = sorted(((float(heard @ p / np.linalg.norm(p)), n) for n, p in self._prints.items()), reverse=True)
        best, number = likeness[0] if likeness else (-1.0, 0)
        second = likeness[1][0] if len(likeness) > 1 else -1.0
        if best >= (SAME_LONG if seconds >= LONG else SAME):
            return number if best - second >= MARGIN else None
        if seconds < TO_LEARN:
            return None
        if len(self._prints) >= MOST:
            # someone passing by, or a video, rather than a player who gave their name
            forgotten = next((n for n in self._prints if n not in self._names), next(iter(self._prints)))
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
