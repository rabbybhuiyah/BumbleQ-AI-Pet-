"""What the panel, the edge agent and the pet must agree on about a camera, in edge/camera-control.json.

Privacy mode, how the head tracks people, and when someone last steered it by hand. The agent and the
pet are separate programs, so they also take turns at the camera's single speaker here.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

log = logging.getLogger("shared")
FILE = Path(__file__).resolve().parent.parent / "camera-control.json"
TRACKING = ("off", "talking", "always")
BY_HAND_SECONDS = 30.0  # the pet leaves the head alone this long after someone steered it
SETTLE_SECONDS = 6.0  # a turn or a night vision switch, and the late picture of it
_LOCAL = threading.Lock()


class Shared:
    def __init__(self, path: Path = FILE) -> None:
        self._path, self._stamp, self._cameras = path, None, {}
        self._broken = False
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            stat = self._path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stamp != self._stamp:
                cameras = json.loads(self._path.read_text(encoding="utf-8"))
                if not isinstance(cameras, dict) or not all(isinstance(c, dict) for c in cameras.values()):
                    raise ValueError
                self._cameras, self._stamp, self._broken = cameras, stamp, False
        except FileNotFoundError:
            self._cameras, self._stamp, self._broken = {}, None, False
        except PermissionError:
            pass  # being replaced this instant; what it said before still holds
        except (OSError, ValueError):
            if not self._broken:
                log.warning("camera-control.json cannot be read: treating cameras as private")
            self._broken = True
        return self._cameras

    def get(self, camera: str) -> dict:
        with self._lock:
            return dict(self._read().get(camera, {}))

    def set(self, camera: str, **changes) -> None:
        with self._lock:
            cameras = {**self._read()}
            cameras[camera] = {**cameras.get(camera, {}), **changes}
            fresh = self._path.with_suffix(".new")
            fresh.write_text(json.dumps(cameras, indent=1), encoding="utf-8")
            for attempt in range(20):
                try:
                    os.replace(fresh, self._path)
                    break
                except PermissionError:  # Windows: the other program is reading it
                    if attempt == 19:
                        raise
                    time.sleep(0.02)

    def private(self, camera: str) -> bool:
        """Whether picture and sound are off. A file nobody can read counts as yes."""
        with self._lock:
            state = self._read().get(camera, {})
            return self._broken or bool(state.get("private"))

    def tracking(self, camera: str) -> str:
        how = self.get(camera).get("tracking")
        return how if how in TRACKING else "talking"

    def by_hand(self, camera: str) -> bool:
        at = self.get(camera).get("steered_at")
        return isinstance(at, (int, float)) and 0 <= time.time() - at < BY_HAND_SECONDS

    def disturbed(self, camera: str) -> bool:
        """Whether the panel just turned the head or switched the picture, which is not a touch."""
        at = self.get(camera).get("changed_at")
        return isinstance(at, (int, float)) and 0 <= time.time() - at < SETTLE_SECONDS

    def may_move(self, camera: str) -> bool:
        """Whether the pet may turn its head by itself."""
        return not self.private(camera) and not self.by_hand(camera)


class SpeakerBusy(RuntimeError):
    pass


@contextlib.contextmanager
def speaker_turn(wait: float = 20.0, path: Path = FILE.with_name("speaker.lock")) -> Iterator[None]:
    """Holds the camera's speaker. Two connections at once jam it until the camera restarts."""
    until = time.monotonic() + wait
    if not _LOCAL.acquire(timeout=wait):
        raise SpeakerBusy("the speaker is in use")
    try:
        with open(path, "a+b") as file:
            while not _lock(file):
                if time.monotonic() >= until:
                    raise SpeakerBusy("the speaker is in use")
                time.sleep(0.05)
            try:
                yield
            finally:
                _unlock(file)
    finally:
        _LOCAL.release()


if os.name == "nt":
    import msvcrt

    def _lock(file) -> bool:
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(file) -> None:
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(file) -> bool:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(file) -> None:
        fcntl.flock(file, fcntl.LOCK_UN)
