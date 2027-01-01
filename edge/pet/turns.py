"""Taking turns in a talk: starts its voice early, lets people finish first, and notices quickly when someone breaks in."""
from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Iterable, Iterator

import numpy as np

QUIET = 200  # of 32768: softer than this is the silence before a voice begins
LEAD = 240  # samples of it that stay, so the first letter is not clipped
PACKET = 160  # the speaker takes its sound in parts of this size, and fills a shorter one up with silence
RATE = 8000
IN_TIME = 0.6  # seconds before a sentence ends that the next one is handed over
GIVE_WAY = 2.5  # seconds it waits for someone who is still talking before it starts
LISTEN_EVERY = 0.1
ENOUGH = 0.8  # seconds of someone's speech that can be understood before they are done
MORE = 0.5  # and how much more of it is needed for another look


def ahead(pieces: Iterable) -> Iterator:
    """The same pieces, but fetched from this moment on instead of when the first is asked for: the voice is made while
    the camera's speaker is still being opened. The silence before the very first sound is left out."""
    made: queue.Queue = queue.Queue()
    done = object()

    def fetch() -> None:
        try:
            for piece in pieces:
                made.put(piece)
            made.put(done)
        except Exception as exc:  # handed to whoever plays it
            made.put(exc)

    threading.Thread(target=fetch, daemon=True).start()

    def give() -> Iterator:
        begun = False
        while (piece := made.get()) is not done:
            if isinstance(piece, Exception):
                raise piece
            if not begun and isinstance(piece, np.ndarray):
                loud = np.flatnonzero(np.abs(piece.astype(np.int32)) > QUIET)
                if not len(loud):
                    continue
                piece = piece[max(0, loud[0] - LEAD) // PACKET * PACKET:]
            begun = True
            yield piece

    return give()


def give_way(talking: Callable[[], bool], stop) -> None:
    """Waits while someone is still talking, but not for ever: a noisy room must not silence it. To be called before the
    speaker is opened, because a camera may turn its microphone off from then on."""
    for _ in range(int(GIVE_WAY / 0.05)):
        if stop.is_set() or not talking():
            return
        time.sleep(0.05)


def sentences(pieces: Iterable, full_stop: object, stop, enough) -> Iterator:
    """The pieces without their full stops. Ends at once when `stop` is set, but only between two sentences when it has
    said `enough`: so a sentence is handed over no sooner than the one before it is nearly over."""
    over = time.monotonic()  # when all it was given will have been played
    for piece in pieces:
        if stop.is_set():
            return
        if piece is not full_stop:
            if isinstance(piece, np.ndarray):
                over = max(over, time.monotonic()) + len(piece) / RATE
            yield piece
            continue
        while not enough.is_set() and not stop.is_set() and time.monotonic() < over - IN_TIME:
            time.sleep(0.05)
        if enough.is_set():
            return


def watch(hear: Callable[[], np.ndarray | None], over: Callable[[], bool], broken_in: Callable[[np.ndarray], bool],
          rate: int) -> None:
    """While it talks, looks at what someone is saying before they have finished; ends once they broke in, or it is done."""
    def run() -> None:
        looked = 0
        while not over():
            time.sleep(LISTEN_EVERY)
            clip = hear()
            if clip is None:
                looked = 0
                continue
            if len(clip) < looked:  # another phrase
                looked = 0
            if len(clip) < ENOUGH * rate or len(clip) - looked < MORE * rate:
                continue
            looked = len(clip)
            if broken_in(clip):
                return

    threading.Thread(target=run, daemon=True).start()
