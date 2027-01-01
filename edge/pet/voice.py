"""Bumble Q's voice: a bright, puppy-like kid voice.

The voice it has always had is Microsoft Edge's free child voice — Ana (a real little-girl
voice) for English and Nabanita pitched high for Bangla — and that is the default. A
childlike ElevenLabs voice (see below) can be switched on with PET_VOICE=elevenlabs in
edge/.env. It replies in English or Bangla, whichever it was spoken to in.
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import config
from .camera import SPEAKER_RATE

log = logging.getLogger("pet")

PART = 0.4
RETRIES = (0.3, 1.0)  # seconds to wait before asking the voice service again
# Edge's speech service sometimes stalls or drops the websocket before any audio; the library's
# defaults (10 s connect, 60 s receive) make one lost sentence cost a silent half minute.
CONNECT_TIMEOUT = 4
RECEIVE_TIMEOUT = 8
HEDGE_SECONDS = 1.5  # a second connection is opened when the first has been silent this long
MAX_ATTEMPTS = 3  # connections tried for one sentence before giving up

# --- ElevenLabs: a childlike, eager kid voice ------------------------------------------
# Override with PET_VOICE_ID or ELEVENLABS_VOICE_ID in edge/.env. Any voice from the
# shared library or the account works; eleven_v3 speaks Bangla.
API = "https://api.elevenlabs.io/v1"
VOICE = "eRExbYUuATnn9e2um0J1"  # Kunibert Cuddle - Sweet & Puppyish (high, soft, squeaky kid voice)
MODEL = "eleven_v3"
VOICE_SETTINGS = {"stability": 0.5, "similarity_boost": 0.75, "speed": 1.05}
TIMEOUT = 20

# --- the free backup: language -> (voice, speed in percent, pitch in Hz) ---------------
# the mood adds to speed and pitch.  Slow, like a toddler learning to talk (the baby in the
# reference clip speaks ~3.5 syllables a second against ~5 for an adult).
VOICES = {"en": ("en-US-AnaNeural", -8, 15), "bn": ("bn-BD-NabanitaNeural", -18, 45)}

# Who speaks: "edge" (default, its old puppy-like kid voice) or "elevenlabs"
SPEAKER = (os.environ.get("PET_VOICE") or config.load().get("PET_VOICE") or "edge").strip().lower()

# The old Edge kid voice, pitched and formant-shifted up into the baby's range (no cloning
# available on this ElevenLabs plan). The reference baby (tts-probe/kid_clips) measures
# f0 372 Hz median, 10-90% 256-516 Hz, ~3.5 syllables/s; our voice starts at 286 Hz (bn) /
# 333 Hz (en) — so x1.32 / x1.12 lands the median on 372 Hz. 1.0 turns the effect off.
BABY = {"bn": 1.32, "en": 1.12}

# It answers in the language it was spoken to in (voice.language), English or Bangla.


def language(text: str) -> str:
    """The language a piece of text is written in."""
    return "bn" if re.search(r"[\u0980-\u09FF]", text) else "en"


def sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?।])\s+", text.strip()) if re.search(r"\w", s)]


FULL_STOP = object()  # comes after the sound of a whole sentence, when asked for


def pieces(texts: str | Iterable[str], rate: int = 0, pitch: int = 0, stops: bool = False) -> Iterator[np.ndarray]:
    """The text as audio, as soon as it can be had. Sentences may still be arriving; the next one is
    fetched while the one before it plays."""
    made: queue.Queue = queue.Queue()

    def make() -> None:
        try:
            with ThreadPoolExecutor(4) as pool:
                for text in [texts] if isinstance(texts, str) else texts:
                    for sentence in sentences(text):
                        audio: queue.Queue = queue.Queue()
                        made.put((audio, sentence))
                        pool.submit(_fill, audio, sentence, rate, pitch)
            made.put(None)
        except Exception as exc:  # handed to whoever plays it
            made.put(exc)

    threading.Thread(target=make, daemon=True).start()
    said = False
    while (item := made.get()) is not None:
        audio, sentence = item if isinstance(item, tuple) else (item, "")
        if isinstance(audio, Exception):
            if said:
                log.warning("the voice stopped early: %s", type(audio).__name__)
                return
            raise audio
        while True:
            pcm = audio.get()
            if pcm is None:
                break
            if isinstance(pcm, Exception):
                if not said:
                    raise pcm
                # One sentence could not be spoken: drop it and keep the rest of the answer.
                log.warning("a sentence could not be spoken (%s); going on", type(pcm).__name__)
                break
            said = True
            yield pcm
        if stops and re.search(r"[.!?।][\"')\]]*\s*$", sentence):  # not after a mere clause
            yield FULL_STOP


# Fixed lines that must come out at once (a tap on the head, waking up): synthesised once at start-up.
_READY: dict[str, np.ndarray] = {}


def preload(texts: Iterable[str]) -> None:
    """Synthesise short fixed lines ahead of time so they can be spoken the moment they are needed."""
    for text in texts:
        for sentence in sentences(text):
            if sentence in _READY:
                continue
            try:
                parts = list(speak(sentence, 0, 0))
            except Exception as exc:  # no voice service just now: it will simply use the normal path
                log.info("could not preload a line (%s)", type(exc).__name__)
                continue
            if parts:
                _READY[sentence] = np.concatenate(parts)
    log.info("fixed lines ready: %d", len(_READY))


def _fill(audio: queue.Queue, sentence: str, rate: int, pitch: int) -> None:
    """One sentence as audio. Asks again if the service fails, unless part was already said."""
    ready = _READY.get(sentence)
    if ready is not None:  # already synthesised: no waiting at all
        audio.put(ready)
        audio.put(None)
        return
    for wait in (*RETRIES, None):
        said = False
        try:
            for pcm in speak(sentence, rate, pitch):
                said = True
                audio.put(pcm)
            audio.put(None)
            return
        except Exception as exc:
            if said or wait is None:
                audio.put(exc)
                return
            log.info("the voice service failed (%s), trying again", type(exc).__name__)
            time.sleep(wait)


def speak(text: str, rate: int = 0, pitch: int = 0) -> Iterator[np.ndarray]:
    """The text as audio for the camera's speaker, in parts as the service sends them."""
    if SPEAKER == "elevenlabs":
        key = _key()
        if key:
            try:
                chunks = _eleven(text, key)
                first = next(chunks)  # connects (or fails) here, before any fallback decision
            except StopIteration:
                return iter(())
            except Exception as exc:
                log.info("ElevenLabs voice failed (%s), using the backup voice", type(exc).__name__)
            else:
                return decode(chain_first(first, chunks))
    factor = BABY.get(language(text), 1.0)
    if factor > 1.0 and _ffmpeg():
        return _baby_edge(text, rate, pitch, factor)
    return decode(_edge(text, rate, pitch))


def _ffmpeg() -> str | None:
    """Where ffmpeg is: on PATH, or the usual Windows places (WinGet, chocolatey, C:\\ffmpeg)."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    for path in (os.path.join(local, r"Microsoft\WinGet\Links\ffmpeg.exe"),
                 r"C:\ProgramData\chocolatey\bin\ffmpeg.exe", r"C:\ffmpeg\bin\ffmpeg.exe"):
        if path and os.path.exists(path):
            return path
    return None


def _baby_edge(text: str, rate: int, pitch: int, factor: float) -> Iterator[np.ndarray]:
    """The Edge voice, pitched and formant-shifted up by `factor` (same length) for a baby sound.

    asetrate makes the 24 kHz audio play faster (pitch AND speed x factor); atempo undoes the
    speed only, so pitch and formants stay raised — the chipmunk/toddler effect.

    The mp3 is piped through ffmpeg as it arrives, so the first words come out in about a second;
    waiting for the whole sentence to be fetched and converted made every answer late.
    """
    chain_filter = f"asetrate={int(24000 * factor)},aresample=8000,atempo={1 / factor:.6f}"
    command = [_ffmpeg(), "-loglevel", "error", "-i", "pipe:0", "-af", chain_filter,
               "-f", "s16le", "-ac", "1", "-ar", str(SPEAKER_RATE), "pipe:1"]
    try:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    except Exception as exc:
        log.info("pitch-up failed (%s), using the plain voice", type(exc).__name__)
        yield from decode(_edge(text, rate, pitch))
        return
    mp3: list[bytes] = []
    trouble: list[BaseException] = []

    def feed() -> None:
        try:
            for chunk in _edge(text, rate, pitch):
                mp3.append(chunk)
                proc.stdin.write(chunk)
        except BaseException as exc:  # the voice service failed, or gave nothing at all
            trouble.append(exc)
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    threading.Thread(target=feed, daemon=True).start()
    step = int(PART * SPEAKER_RATE / 2) * 2  # bytes: half a part, so the first sound is heard sooner
    said = False
    try:
        while True:
            data = proc.stdout.read(step)
            if not data:
                break
            said = said or len(data) > 0
            yield np.frombuffer(data[:len(data) // 2 * 2], dtype=np.int16)
    finally:
        try:
            proc.stdout.close()
            proc.wait(timeout=TIMEOUT)
        except Exception:
            proc.kill()
    if not said:  # nothing came out of ffmpeg: say it with the plain voice instead
        if mp3:
            yield from decode(iter(mp3))
        elif trouble:
            raise trouble[0]
        else:
            return


def chain_first(first: bytes, rest: Iterator[bytes]) -> Iterator[bytes]:
    yield first
    yield from rest


def _key() -> str:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        key = config.load().get("ELEVENLABS_API_KEY", "").strip()
    return key


def _voice() -> str:
    return (os.environ.get("PET_VOICE_ID") or config.load().get("ELEVENLABS_VOICE_ID")
            or VOICE).strip()


def _eleven(text: str, key: str) -> Iterator[bytes]:
    """Text to speech from ElevenLabs, as mp3 chunks while they arrive."""
    body = {"text": text, "model_id": MODEL, "voice_settings": VOICE_SETTINGS}
    request = urllib.request.Request(
        f"{API}/text-to-speech/{_voice()}/stream?output_format=mp3_44100_128",
        data=json.dumps(body).encode(),
        headers={"xi-api-key": key, "content-type": "application/json", "accept": "audio/mpeg"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:
        while data := reply.read1(4096) if hasattr(reply, "read1") else reply.read(4096):
            yield data


def _edge_stream(text: str, rate: int, pitch: int) -> Iterator[bytes]:
    """One Edge speech connection: the sentence's mp3 chunks as they arrive."""
    import edge_tts

    voice, usual_rate, usual_pitch = VOICES[language(text)]
    stream = edge_tts.Communicate(text, voice, rate=f"{usual_rate + rate:+d}%",
                                  pitch=f"{usual_pitch + pitch:+d}Hz",
                                  connect_timeout=CONNECT_TIMEOUT, receive_timeout=RECEIVE_TIMEOUT,
                                  max_retries=1).stream_sync()
    return (part["data"] for part in stream if part["type"] == "audio")


def _edge(text: str, rate: int, pitch: int) -> Iterator[bytes]:
    """The free Microsoft Edge voice, hedged: Edge's service now and then sits silent for 5-10 s
    (or closes) before saying anything. If the first connection is silent for HEDGE_SECONDS a
    second one is opened, and whichever speaks first is the one we listen to."""
    items: queue.Queue = queue.Queue()
    pending: set[int] = set()
    started = 0
    last_error: Exception | None = None

    def run(attempt: int) -> None:
        try:
            for data in _edge_stream(text, rate, pitch):
                items.put((attempt, data, None))
        except Exception as exc:  # no audio at all, or the socket closed mid-way
            items.put((attempt, None, exc))
        else:
            items.put((attempt, None, None))

    def start() -> None:
        nonlocal started
        attempt = started
        started += 1
        pending.add(attempt)
        threading.Thread(target=run, args=(attempt,), daemon=True).start()

    start()
    hedge_at = time.monotonic() + HEDGE_SECONDS
    winner: int | None = None
    while True:
        if winner is None and time.monotonic() >= hedge_at and started < MAX_ATTEMPTS:
            start()
            hedge_at = time.monotonic() + HEDGE_SECONDS
        timeout = None if winner is not None else max(0.05, hedge_at - time.monotonic())
        try:
            attempt, data, exc = items.get(timeout=timeout)
        except queue.Empty:
            continue
        if winner is not None and attempt != winner:
            continue  # a late answer from a losing connection: ignore it
        if data is not None:
            winner = attempt
            yield data
            continue
        pending.discard(attempt)
        if winner is None:
            if exc is not None:
                last_error = exc
            if pending:  # another connection may still answer
                continue
            if started < MAX_ATTEMPTS:
                start()  # nothing left trying: open a fresh connection now
                continue
            if last_error is not None:
                raise last_error
            return
        if exc is not None:
            raise exc
        return


def without_id3(mp3: Iterable[bytes]) -> Iterator[bytes]:
    """Drop a leading ID3v2 tag: ElevenLabs mp3s start with one, Edge's do not, and the
    bare mp3 parser below cannot decode the tag as audio."""
    pieces = iter(mp3)
    head = b""
    for chunk in pieces:
        head += chunk
        if len(head) >= 10:
            break
    if not head:
        return
    if head[:3] == b"ID3":
        size = 0
        for byte in head[6:10]:
            size = (size << 7) | (byte & 0x7F)
        skip = 10 + size + (10 if head[5] & 0x10 else 0)  # header + tag body (+ footer)
        while len(head) < skip:
            more = next(pieces, b"")
            if not more:
                break
            head += more
        head = head[skip:]
    if head:
        yield head
    yield from pieces


def decode(mp3: Iterable[bytes]) -> Iterator[np.ndarray]:
    """MP3 data to audio for the speaker, in parts of at least PART seconds so playing does not stutter."""
    import av

    codec = av.CodecContext.create("mp3", "r")
    resample = av.AudioResampler(format="s16", layout="mono", rate=SPEAKER_RATE).resample
    waiting: list[np.ndarray] = []

    def sound(packets) -> None:
        for packet in packets:
            for frame in codec.decode(packet):
                waiting.extend(f.to_ndarray().ravel() for f in resample(frame))

    for data in without_id3(mp3):
        sound(codec.parse(data))
        if sum(map(len, waiting)) >= PART * SPEAKER_RATE:
            yield np.concatenate(waiting).astype(np.int16)
            waiting.clear()
    sound([*codec.parse(b""), None])
    waiting.extend(f.to_ndarray().ravel() for f in resample(None))
    if waiting:
        yield np.concatenate(waiting).astype(np.int16)
