"""Bumble Q feels a tap on its head by the shake it gives the picture.

The microphone alone cannot tell a tap from a clap, a door or a sharp word. A tap
on the camera's body also jolts its picture, so the pet only believes a knock
when the frames the edge agent already serves on this computer move at the same
time. The picture is read from the live view (see agent.liveview); it is local
and nothing is stored.
"""
from __future__ import annotations

import threading
import time
import urllib.request
from collections import deque

import cv2
import numpy as np

SIZE = (64, 36)  # the picture is cut down to this before frames are compared
BRIGHTNESS = 12  # grey levels a pixel has to jump to count as changed
SHAKE = 0.22  # share of the picture that changes between frames during a jolt
WINDOW = 0.6  # seconds a shake still counts after it happened
POLL = 0.06  # seconds between frames
TIMEOUT = 15.0  # the live view answers at once, or waits up to its own limit


def changed(before: np.ndarray, after: np.ndarray) -> float:
    """Share of the small picture that jumped between two frames."""
    return float((np.abs(after - before) > BRIGHTNESS).mean())


class Shake:
    """Watches the camera's live view and remembers when the picture jolted."""

    def __init__(self, live_url: str, camera_id: str, watch: bool = True) -> None:
        self._url = f"{live_url}/live/{camera_id}.jpg"
        self._times: deque[float] = deque(maxlen=40)
        self._lock = threading.Lock()
        if watch:
            threading.Thread(target=self._run, daemon=True).start()

    def felt(self) -> bool:
        """Whether the camera shook in the last WINDOW seconds."""
        with self._lock:
            return any(t >= time.monotonic() - WINDOW for t in self._times)

    def saw(self, when: float) -> None:
        """Records a shake at the given time (monotonic seconds)."""
        with self._lock:
            self._times.append(when)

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
            small = cv2.resize(frame, SIZE, interpolation=cv2.INTER_AREA).astype(np.float32)
            if prev is not None and changed(prev, small) >= SHAKE:
                self.saw(time.monotonic())
            prev = small
            time.sleep(POLL)
