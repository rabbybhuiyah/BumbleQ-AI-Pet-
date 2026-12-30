"""Measures this camera: how its head moves, how late the pet's voice comes back, and what its call button does.

    python -m pet.measure           with Bumble Q closed, Docker running, and nobody talking (about 2 minutes)
    python -m pet.measure button    also asks you to press the button on its head

The answers go to edge/camera-measured.json, which the pet reads when it starts. No picture or sound is kept.
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
from pathlib import Path
from urllib.parse import urlsplit

import cv2
import numpy as np

from agent.uplink import Uplink

from . import config
from .camera import Head, Speaker, onvif
from .ears import RATE, Taps
from .motion import FILE, Motion
from .shake import FINE, moved
from .sounds import sound

SPEEDS = (0.1, 0.2, 0.35, 0.5)
MOVED = 4.0  # pixels of FINE; less is noise
SETTLE = 2.0  # seconds until the video shows where the head stopped


class Eye:
    """The newest picture, straight from the camera."""

    def __init__(self, source: str) -> None:
        self.picture: np.ndarray | None = None
        threading.Thread(target=self._run, args=(source,), daemon=True).start()

    def _run(self, source: str) -> None:
        while True:
            video = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
            while True:
                ok, frame = video.read()
                if not ok:
                    break
                self.picture = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), FINE, interpolation=cv2.INTER_AREA).astype(np.float32)
            time.sleep(1)

    def settled(self) -> np.ndarray:
        time.sleep(SETTLE)
        if self.picture is None:
            raise RuntimeError("no picture from the camera")
        return self.picture


def verdict(rates: dict[float, float], swell: float, slow: float, request: float) -> Motion:
    """What the measurements mean. rates: pixels per second at each speed. swell: pixels moved while the speed was
    changed on the way; slow: pixels the same time takes at the first speed alone."""
    moving = [speed for speed, rate in rates.items() if rate >= MOVED]
    slowest = min(moving, default=0.5)
    fastest = max(moving, default=0.5)
    obeys = len(moving) >= 2 and rates[slowest] <= 0.75 * rates[fastest] * max(1.0, 1.3 * slowest / fastest)
    return Motion(bool(obeys and swell >= 1.25 * slow), slowest, round(max(request, 0.02), 3))


def motion(head: Head, eye: Eye) -> Motion:
    took = []

    def move(*steps: tuple[float, float]) -> float:
        """Moves at each (speed, seconds) without stopping in between. Returns how far the picture went."""
        before = eye.settled()
        try:
            for speed, seconds in steps:
                at = time.monotonic()
                head._go(speed, 0.0)
                took.append(time.monotonic() - at)
                time.sleep(max(0.0, seconds - took[-1]))
        finally:
            head._stop()
        return moved(before, eye.settled())

    way = 1 if move((0.5, 0.3)) >= MOVED else -1  # away from the end of its reach
    if way == 1:
        move((-0.5, 0.3))
    rates = {}
    for speed in SPEEDS:
        seconds = 1.0 if speed <= 0.2 else 0.5
        rates[speed] = move((way * speed, seconds)) / seconds
        move((-way * speed, seconds))
        print(f"  speed {speed}: {rates[speed]:.0f} pixels a second")
    slow = move((way * 0.15, 0.5), (way * 0.15, 0.5))
    move((-way * 0.15, 1.0))
    swell = move((way * 0.15, 0.5), (way * 0.4, 0.5))
    move((-way * 0.4, 0.5), (-way * 0.15, 0.5))
    print(f"  steady: {slow:.0f} pixels, speeding up on the way: {swell:.0f} pixels")
    return verdict(rates, swell, slow, float(np.median(took)))


class Microphone:
    """How loud it is, moment by moment."""

    def __init__(self, source: str) -> None:
        self.levels: list[tuple[float, float]] = []
        self.taps, self._feel = 0, Taps()
        threading.Thread(target=self._run, args=(source,), daemon=True).start()

    def _run(self, source: str) -> None:
        import av

        with av.open(source, timeout=10, options={"rtsp_transport": "tcp", "allowed_media_types": "audio", "fflags": "nobuffer"}) as stream:
            mono = av.AudioResampler(format="flt", layout="mono", rate=RATE)
            for frame in stream.decode(audio=0):
                for f in mono.resample(frame):
                    block = f.to_ndarray().ravel()
                    self.levels.append((time.monotonic(), float(np.sqrt(np.mean(block ** 2)))))
                    self.taps += self._feel.feed(block)


def lateness(levels: list[tuple[float, float]], began: float, ended: float) -> float | None:
    """Seconds from the last sound that was sent to the last one that came back, or None if none did."""
    quiet = [level for at, level in levels if began - 3 <= at < began]
    floor = max(4 * float(np.median(quiet)), 0.008) if quiet else 0.02
    late = [at - ended for at, level in levels if ended - 0.2 <= at <= ended + 4 and level > floor]
    return max(late) if late else None


def echo(speaker: Speaker, mic: Microphone) -> float | None:
    late = []
    for _ in range(3):
        time.sleep(3.5)
        began, ended = time.monotonic(), []
        speaker.play([np.concatenate([sound("hello")] * 4)], ended=lambda: ended.append(time.monotonic()))
        time.sleep(3)
        late.append(lateness(mic.levels, began, ended[0]))
    print("  came back after:", ", ".join("nothing" if s is None else f"{s:.2f} s" for s in late))
    heard = [s for s in late if s is not None]
    return round(min(max(max(heard) + 0.25, 0.4), 3.0), 2) if heard else None


def button(source: str, mic: Microphone, seconds: float = 25.0) -> dict:
    """Which events the camera sends, and how many knocks the microphone hears, while someone presses the button."""
    events = "http://www.onvif.org/ver10/events/wsdl"
    path, topics = None, set()
    try:
        reply = onvif(source, "/onvif/event_service", "CreatePullPointSubscription", events)
        address = re.search(r"<(?:\w+:)?Address>([^<]+)</", reply)
        path = urlsplit(address[1].strip()).path if address else None
    except (OSError, RuntimeError) as exc:
        print(f"  it does not offer events ({type(exc).__name__})")
    before, until = mic.taps, time.monotonic() + seconds
    print(f"  Now press the button on its head 3 times, slowly. You have {seconds:.0f} seconds.")
    while time.monotonic() < until:
        if path is None:
            time.sleep(0.5)
            continue
        try:
            reply = onvif(source, path, "PullMessages", events, "<Timeout>PT2S</Timeout><MessageLimit>20</MessageLimit>", timeout=8)
            for topic in re.findall(r"<(?:\w+:)?Topic[^>]*>([^<]+)</", reply):
                if topic not in topics:
                    print(f"  event: {topic}")
                topics.add(topic)
        except (OSError, RuntimeError):
            time.sleep(1)
    knocks = mic.taps - before
    print(f"  events: {len(topics)}, knocks heard: {knocks}")
    return {"events": sorted(topics), "knocks": knocks}


def save(found: dict, file: Path = FILE) -> None:
    try:
        before = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        before = {}
    part = file.with_suffix(".part")
    part.write_text(json.dumps({**(before if isinstance(before, dict) else {}), **found}, indent=1), encoding="utf-8")
    os.replace(part, file)


def main() -> int:
    from .main import already_running

    if already_running():
        print("Close Bumble Q first: the camera has only one speaker and one neck.")
        return 1
    keys = config.load()
    try:
        cameras = Uplink("http://localhost:8010", keys.get("RV_DEVICE_TOKEN", "")).fetch_config().cameras
    except Exception as exc:
        print(f"The dashboard did not answer ({type(exc).__name__}). Is Docker running?")
        return 1
    source = next((c.source for c in cameras if c.source and c.source.startswith("rtsp://")), None)
    if source is None:
        print("The dashboard has no camera with an RTSP address.")
        return 1
    eye, mic = Eye(source), Microphone(source)
    time.sleep(6)
    print("1. How the head moves")
    try:
        how = motion(Head(source), eye)
        save({"motion": vars(how)})
        print("  It can glide." if how.glides else "  It has only one speed, so it will make slow single moves.")
    except (OSError, RuntimeError) as exc:
        print(f"  that did not work: {type(exc).__name__}: {exc}" if isinstance(exc, RuntimeError) else f"  that did not work: {type(exc).__name__}")
    print("2. How late its voice comes back. Please be quiet; it will chirp three times.")
    try:
        late = echo(Speaker(source), mic)
        if late is not None:
            save({"echo_seconds": late})
        print(f"  It will stay deaf for {late} s after it speaks." if late else "  Its microphone is off while it speaks, so the usual 0.9 s stays.")
    except (OSError, RuntimeError, IndexError) as exc:
        print(f"  that did not work: {type(exc).__name__}")
    if "button" in sys.argv[1:]:
        print("3. The button")
        save({"button": button(source, mic)})
    print("Done. Start Bumble Q again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
