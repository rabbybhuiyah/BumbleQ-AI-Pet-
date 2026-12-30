"""Bumble Q feels a tap on its head by the shake it gives the picture, and notices movement.

The microphone alone cannot tell a tap from a clap, a door or a sharp word. A tap
on the camera's body also jolts its picture, so the pet only believes a knock
when the frames the edge agent already serves on this computer move at the same
time. The picture is read from the live view (see agent.liveview); it is local
and nothing is stored. Frames are ignored while the pet turns its own head.
"""
from __future__ import annotations

import threading
import time
import urllib.request
from collections import deque
from collections.abc import Callable

import cv2
import numpy as np

JOLT = 0.22  # share of the picture that changes in a strong jolt
ALIGNED = 0.5  # when the whole picture moves, at most this share of the change may be left over
FINE = (480, 270)  # a light tap moves the whole picture by a fraction of a pixel at this size
SIZE = (64, 36)  # the picture is cut down to this before frames are compared
BRIGHTNESS = 12  # grey levels a pixel has to jump to count as changed
MOTION = 0.01  # share of the picture that changes when something moves; a calm room stays under 0.001
WINDOW = 0.6  # seconds a shake still counts after it happened
LATE = 1.0  # seconds the picture may arrive after the sound
TURNED = 0.2  # share of the picture that differs after a turn; a turn at the end of its reach stays under 0.1
TURN_LATE = 3.0  # seconds until the picture shows a turn
BLIND = 6.0  # seconds without a new picture
POLL = 0.03  # seconds between frames
TIMEOUT = 15.0  # the live view answers at once, or waits up to its own limit


def changed(before: np.ndarray, after: np.ndarray) -> float:
    """Share of the small picture that jumped between two frames."""
    return float((np.abs(after - before) > BRIGHTNESS).mean())


def moved(before: np.ndarray, after: np.ndarray) -> float:
    """How far the whole picture moved, in pixels of FINE. Someone walking by does not move all of it."""
    (dx, dy), _ = cv2.phaseCorrelate(before, after, _WINDOW)
    return float(np.hypot(dx, dy))


def _shift(before: np.ndarray, after: np.ndarray) -> tuple[float, float]:
    (dx, dy), _ = cv2.phaseCorrelate(before, after, _WINDOW)
    return float(dx), float(dy)


def residual(prev_fine: np.ndarray, prev_small: np.ndarray, fine: np.ndarray, small: np.ndarray,
             dx: float, dy: float) -> float:
    """Share of the picture still different once the whole picture is shifted back by (dx, dy).

    A tap jolts the camera body: every pixel moves together, so undoing the shift leaves almost
    nothing behind. A person walking or waving changes part of the picture only, so a large share
    stays different even after the best whole-frame shift (that shift is then small and meaningless).
    """
    best = 1.0
    for sx, sy in ((dx, dy), (-dx, -dy)):
        moved_back = cv2.warpAffine(prev_fine, np.float32([[1, 0, sx], [0, 1, sy]]), FINE,
                                    borderMode=cv2.BORDER_REPLICATE)
        back_small = cv2.resize(moved_back, SIZE, interpolation=cv2.INTER_AREA)
        best = min(best, changed(back_small, small))
    return float(best)


_WINDOW = cv2.createHanningWindow(FINE, cv2.CV_32F)


class Shake:
    """Watches the camera's live view and remembers how much the picture changed."""

    def __init__(self, live_url: str, camera_id: str, still: Callable[[], bool] = lambda: True,
                 watch: bool = True) -> None:
        self._url = f"{live_url}/live/{camera_id}.jpg"
        self._still = still
        self._changes: deque[tuple[float, float, float, float]] = deque(maxlen=200)  # when, share, shift, residual
        self.last = (0.0, 0.0, 0.0)  # the (share, shift, residual) behind the last felt() answer
        self._last_picture = time.monotonic()
        self._picture: np.ndarray | None = None
        self._photo: bytes | None = None
        self._lock = threading.Lock()
        if watch:
            threading.Thread(target=self._run, daemon=True).start()

    def sees(self) -> bool:
        """Whether pictures are arriving."""
        return time.monotonic() - self._last_picture < BLIND

    def photo(self) -> bytes | None:
        """The newest picture as it came (JPEG), or None without one."""
        return self._photo if self.sees() else None

    def picture(self) -> np.ndarray | None:
        """The newest picture, small, or None without one."""
        return self._picture if self.sees() else None

    def turned(self, before: np.ndarray | None, wait: float = TURN_LATE) -> bool | None:
        """Whether the view is another one than before, so the head really turned; None if it cannot tell."""
        if before is None:
            return None
        end = time.monotonic() + wait
        while True:
            now = self.picture()
            if now is not None and changed(before, now) >= TURNED:
                return True
            if time.monotonic() >= end:
                return None if now is None else False
            time.sleep(0.05)

    def strongest(self, seconds: float = WINDOW) -> tuple[float, float]:
        """The biggest change of the picture in the last seconds: share that changed, pixels it moved."""
        since = time.monotonic() - seconds
        with self._lock:
            lately = [(share, shift) for when, share, shift, *_ in self._changes if when >= since]
        return max((s for s, _ in lately), default=0.0), max((s for _, s in lately), default=0.0)

    def jolt(self, seconds: float = WINDOW) -> tuple[float, float, float]:
        """(share, shift, residual) of the strongest shake in the last seconds (the one that moved most)."""
        since = time.monotonic() - seconds
        with self._lock:
            lately = [(shift, share, res) for when, share, shift, res in self._changes if when >= since]
        if not lately:
            return 0.0, 0.0, 0.0
        shift, share, res = max(lately)
        return share, shift, res

    def felt(self, enough: float, wait: float = LATE, ago: float = 0.0) -> tuple[bool, float, float]:
        """Whether the camera shook since that many seconds ago, waiting for a late picture; and how strongly it did.

        A real tap jolts the whole picture: it moves (shift >= enough) and, once that shift is undone,
        at most half of the changed picture is left over. A person walking or waving can nudge the
        shift estimate too, but the change does not line up with it, so almost all of it is left over.
        """
        start = time.monotonic()
        while True:
            waited = time.monotonic() - start
            shook, share, shift, res = self._jolt(enough, WINDOW + ago + waited)
            if shook or waited + ago >= wait:
                self.last = (share, shift, res)
                return shook, share, shift
            time.sleep(0.03)

    def _jolt(self, enough: float, seconds: float) -> tuple[bool, float, float, float]:
        """(shook, share, shift, residual) from the changes in the last seconds: any one may be a tap."""
        since = time.monotonic() - seconds
        with self._lock:
            lately = [(share, shift, res) for when, share, shift, res in self._changes if when >= since]
        for share, shift, res in lately:
            if share >= JOLT or (shift >= enough and res <= ALIGNED * share):
                return True, share, shift, res
        if lately:
            share, shift, res = max(lately, key=lambda e: e[1])  # strongest one, for the log
            return False, share, shift, res
        return False, 0.0, 0.0, 0.0

    def moving(self) -> bool:
        """Whether something moves in view: more than one change in the last second."""
        since = time.monotonic() - 1.0
        with self._lock:
            return sum(when >= since and share >= MOTION for when, share, *_ in self._changes) >= 2

    def saw(self, when: float, share: float, shift: float = 0.0, residual: float = 0.0) -> None:
        """Records a change of the picture at the given time (monotonic seconds)."""
        with self._lock:
            self._changes.append((when, share, shift, residual))

    def _run(self) -> None:
        prev = None
        while True:
            try:
                with urllib.request.urlopen(self._url, timeout=TIMEOUT) as reply:
                    data = reply.read()
            except OSError:
                prev = None
                time.sleep(0.3)
                continue
            frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
            if frame is None:
                time.sleep(0.1)
                continue
            self._last_picture = time.monotonic()
            fine = cv2.resize(frame, FINE, interpolation=cv2.INTER_AREA).astype(np.float32)
            small = cv2.resize(fine, SIZE, interpolation=cv2.INTER_AREA)
            if prev is not None and self._still():
                dx, dy = _shift(prev[0], fine)
                res = residual(prev[0], prev[1], fine, small, dx, dy)
                self.saw(time.monotonic(), changed(prev[1], small), float(np.hypot(dx, dy)), res)
            prev = fine, small
            self._picture, self._photo = small, data
            time.sleep(POLL)
