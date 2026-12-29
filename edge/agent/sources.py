"""Frame sources: a recorded file (deterministic timestamps), a live RTSP stream,
or a local webcam via ``webcam://<index>``."""
from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Callable, Iterator

import cv2
import numpy as np

log = logging.getLogger("sources")


def is_live(source: str) -> bool:
    return "://" in source


def redact(source: str) -> str:
    """The source with any credentials masked, safe to write to logs."""
    source = re.sub(r"://.*@", "://***@", source)  # greedy: passwords may contain "@" or "/"
    return re.sub(r"(?i)([?&](?:password|passwd|pwd|pass|token)=)[^&]*", r"\1***", source)


def _open(source: str):
    """Open a source with cv2. ``webcam://<index>`` opens a local capture device
    (DirectShow on Windows so indices map to camera devices, not files)."""
    if source.startswith("webcam://"):
        index = int(source[len("webcam://"):].strip() or "0")
        return cv2.VideoCapture(index, cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
    return cv2.VideoCapture(source)


def video_duration(path: str) -> float:
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
    cap.release()
    return frames / fps if frames > 0 else 0.0


def file_frames(path: str, target_fps: float, start_ts: float) -> Iterator[tuple[np.ndarray, float]]:
    """Yields (frame, timestamp) at roughly `target_fps`, timestamps from video time."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError(f"cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, round(fps / target_fps))
    index = 0
    try:
        while True:
            ok = cap.grab()
            if not ok:
                return
            if index % step == 0:
                ok, frame = cap.retrieve()
                if ok:
                    yield frame, start_ts + index / fps
            index += 1
    finally:
        cap.release()


def unless_private(frames: Callable[[], Iterator], private: Callable[[], bool]) -> Iterator:
    """The frames, except in privacy mode: then the camera is closed until it ends."""
    while True:
        if private():
            time.sleep(1)
            continue
        reading = frames()
        try:
            for item in reading:
                if private():
                    break
                yield item
            else:
                return
        finally:
            reading.close()


def live_frames(url: str, target_fps: float, reconnect_delay: float = 5.0) -> Iterator[tuple[np.ndarray, float]]:
    """Yields (frame, wall-clock timestamp) from a stream, reconnecting forever."""
    interval = 1.0 / target_fps
    while True:
        cap = _open(url)
        if not cap.isOpened():
            log.warning("cannot open %s, retrying in %.0fs", redact(url), reconnect_delay)
            time.sleep(reconnect_delay)
            continue
        last = 0.0
        try:
            while True:
                if not cap.grab():
                    log.warning("stream %s dropped, reconnecting", redact(url))
                    break
                now = time.time()
                if now - last >= interval:
                    ok, frame = cap.retrieve()
                    if ok:
                        last = now
                        yield frame, now
        finally:
            cap.release()
        time.sleep(reconnect_delay)
