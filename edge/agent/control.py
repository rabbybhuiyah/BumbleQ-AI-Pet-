"""Camera controls for the dashboard: steer, talk, listen, siren, light, night vision and privacy mode.

They run here, next to the camera, and answer only a dashboard page on this computer whose visitor is
signed in and may use that camera. What a camera can do is asked from the camera itself (ONVIF).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from urllib.parse import urlsplit

import numpy as np

from pet.camera import SPEAKER_RATE, Head, Speaker, onvif
from pet.shared import TRACKING, Shared, SpeakerBusy

log = logging.getLogger("control")
MAX_TALK_SECONDS = 30
SIREN_SECONDS = 10
HIDE_SECONDS = 2.5  # tilting down this long turns the lens to the floor
ASK_AGAIN_SECONDS = 20.0
NIGHT = {"AUTO": "auto", "ON": "day", "OFF": "night"}  # the infrared filter: on by day, off in the dark
NIGHT_BACKWARDS = {"AUTO": "auto", "ON": "night", "OFF": "day"}  # Imou: "on" gives the black-and-white picture (measured)
_WSDL = "http://www.onvif.org/"
MEDIA, PTZ, IMAGING = f"{_WSDL}ver10/media/wsdl", f"{_WSDL}ver20/ptz/wsdl", f"{_WSDL}ver20/imaging/wsdl"
DEVICE = f"{_WSDL}ver10/device/wsdl"


class Refused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def siren(seconds: float = SIREN_SECONDS) -> Iterator[np.ndarray]:
    """A wailing alarm, in short pieces so that it can be stopped."""
    t = np.arange(int(seconds * SPEAKER_RATE)) / SPEAKER_RATE
    pitch = 1150 + 450 * np.sin(2 * np.pi * 1.5 * t)
    wave = np.sign(np.sin(2 * np.pi * np.cumsum(pitch) / SPEAKER_RATE)) * 0.8
    yield from np.array_split((wave * 32767).astype(np.int16), max(1, int(seconds * 5)))


class CameraControl:
    def __init__(self, camera_id: str, source: str, shared: Shared, seen: Callable[[], dict]) -> None:
        self.id, self._source, self._shared, self._seen = camera_id, source, shared, seen
        self._network = source.startswith("rtsp://")
        self._head = Head(source) if self._network else None
        self._can: dict | None = None
        self._asked_at = float("-inf")
        self._asking = threading.Lock()
        self._quiet = threading.Event()
        self._siren_on = False

    # --- what it can do

    def _ask(self, path: str, action: str, namespace: str, body: str = "") -> str:
        return onvif(self._source, path, action, namespace, body, timeout=4)

    def can(self) -> dict | None:
        """What this camera supports, asked once. None while it cannot be reached."""
        with self._asking:
            if self._can is None and self._network and time.monotonic() - self._asked_at >= ASK_AGAIN_SECONDS:
                try:
                    self._can = self._discover()
                except (OSError, RuntimeError) as exc:
                    log.warning("camera %s does not answer: %s", self.id, type(exc).__name__)
                self._asked_at = time.monotonic()
            return self._can

    def _discover(self) -> dict:
        services = self._ask("/onvif/device_service", "GetServices", DEVICE, "<IncludeCapability>false</IncludeCapability>")
        paths = {}
        for service in re.findall(r"(?s)<(?:\w+:)?Service>(.*?)</(?:\w+:)?Service>", services):
            name, address = _all(service, "Namespace"), _all(service, "XAddr")
            if name and address:
                paths[name[0]] = urlsplit(address[0]).path  # only the path: the address may name another host
        can = {"move": PTZ in paths, "night": [], "light": None}
        with _optional("light"):
            if PTZ in paths:
                commands = _all(self._ask(paths[PTZ], "GetNodes", PTZ), "AuxiliaryCommands")
                lights = [c for c in commands if re.search(r"white.?light|spot.?light", c, re.I)]
                pair = [next((c for c in lights if re.search(rf"\b{w}$", c, re.I)), None) for w in ("on", "off")]
                can["light"] = pair if all(pair) else None
        with _optional("night vision"):
            maker = " ".join(_all(self._ask("/onvif/device_service", "GetDeviceInformation", DEVICE), "Manufacturer"))
            self._night = NIGHT_BACKWARDS if re.search(r"imou|lechange|dahua|\blc\b", maker, re.I) else NIGHT
            if IMAGING in paths and MEDIA in paths:
                token = re.search(r'VideoSources[^>]*\btoken="([^"]+)"', self._ask(paths[MEDIA], "GetVideoSources", MEDIA))
                if token:
                    self._imaging, self._video = paths[IMAGING], f"<VideoSourceToken>{token[1]}</VideoSourceToken>"
                    modes = _all(self._ask(self._imaging, "GetOptions", IMAGING, self._video), "IrCutFilterModes")
                    offered = {self._night[m] for m in modes if m in self._night}
                    can["night"] = [m for m in ("auto", "day", "night") if m in offered]
        self._ptz = paths.get(PTZ, "/onvif/ptz_service")
        return can

    def state(self) -> dict:
        private, can = self._shared.private(self.id), self.can()
        night = None
        if can and can["night"]:
            with _optional("night vision"):
                now = _all(self._ask(self._imaging, "GetImagingSettings", IMAGING, self._video), "IrCutFilter")
                night = self._night.get(now[0]) if now else None
        return {
            "reachable": can is not None or not self._network,
            "private": private, "tracking": self._shared.tracking(self.id),
            "people": 0 if private else len(self._seen()["people"]),
            "siren": self._siren_on, "night": night,
            "can": {"move": bool(can and can["move"]), "talk": bool(can), "listen": bool(can),
                    "light": bool(can and can["light"]), "night": can["night"] if can else []},
        }

    # --- what it does

    def do(self, action: str, given: dict) -> None:
        if action == "privacy":
            return self._privacy(_flag(given))
        if action == "tracking":
            if given.get("mode") not in TRACKING:
                raise Refused(422, "Choose off, talking or always.")
            return self._shared.set(self.id, tracking=given["mode"])
        if action == "siren" and not _flag(given):
            return self._quiet.set()
        if self._shared.private(self.id):
            raise Refused(409, "Privacy mode is on.")
        can = self.can()
        if can is None:
            raise Refused(503, "The camera does not answer.")
        if action in ("move", "night", "light"):
            self._shared.set(self.id, changed_at=time.time())
        if action == "move" and can["move"]:
            pan, tilt = (_number(given, k, -1, 1) for k in ("pan", "tilt"))
            seconds = _number(given, "seconds", 0.05, 1.0)
            self._shared.set(self.id, steered_at=time.time())
            self._head.turn(pan, tilt, seconds)
        elif action == "night" and given.get("mode") in can["night"]:
            mode = next(k for k, v in self._night.items() if v == given["mode"])
            self._ask(self._imaging, "SetImagingSettings", IMAGING, self._video + '<ImagingSettings>'
                      f'<IrCutFilter xmlns="{_WSDL}ver10/schema">{mode}</IrCutFilter></ImagingSettings>'
                      "<ForcePersistence>true</ForcePersistence>")
        elif action == "light" and can["light"]:
            command = can["light"][0 if _flag(given) else 1]
            self._ask(self._ptz, "SendAuxiliaryCommand", PTZ,
                      f"<ProfileToken>Profile000</ProfileToken><AuxiliaryData>{command}</AuxiliaryData>")
        elif action == "siren":
            self._start_siren()
        else:
            raise Refused(404, "This camera cannot do that.")

    def talk(self, pcm: bytes) -> None:
        """Plays 16-bit 8 kHz mono sound through the camera."""
        if self._shared.private(self.id):
            raise Refused(409, "Privacy mode is on.")
        if not self._network:
            raise Refused(404, "This camera has no speaker.")
        if not pcm or len(pcm) % 2 or len(pcm) > MAX_TALK_SECONDS * SPEAKER_RATE * 2:
            raise Refused(422, f"Talk for up to {MAX_TALK_SECONDS} seconds at a time.")
        Speaker(self._source).play([np.frombuffer(pcm, "<i2")])

    def _start_siren(self) -> None:
        if self._siren_on:
            return
        self._siren_on = True
        self._quiet.clear()

        def sound() -> None:
            try:
                Speaker(self._source).play(siren(), self._quiet)
            except (OSError, RuntimeError) as exc:
                log.warning("the siren did not sound: %s", type(exc).__name__)
            finally:
                self._siren_on = False

        threading.Thread(target=sound, daemon=True).start()

    def _privacy(self, on: bool) -> None:
        if on == self._shared.private(self.id):
            return
        self._shared.set(self.id, private=on, changed_at=time.time())  # first: picture and sound stop even if the head does not move
        self._quiet.set()
        log.info("privacy mode of camera %s is %s", self.id, "on" if on else "off")
        if self._head is None:
            return

        def turn() -> None:
            try:
                self._head.turn(0.0, -1.0 if on else 1.0, HIDE_SECONDS)
            except (OSError, RuntimeError) as exc:
                log.warning("could not turn the lens: %s", type(exc).__name__)

        threading.Thread(target=turn, daemon=True).start()

    def listen(self) -> Iterator[bytes]:
        """The camera's microphone as 16-bit 16 kHz mono, until privacy mode or the listener ends it."""
        import av

        if self._shared.private(self.id):
            raise Refused(409, "Privacy mode is on.")
        if not self._network:
            raise Refused(404, "This camera has no microphone here.")
        with av.open(self._source, timeout=10, options={
                "rtsp_transport": "tcp", "allowed_media_types": "audio", "fflags": "nobuffer"}) as stream:
            mono = av.AudioResampler(format="s16", layout="mono", rate=16000)
            for frame in stream.decode(audio=0):
                if self._shared.private(self.id):
                    return
                for part in mono.resample(frame):
                    yield part.to_ndarray().tobytes()


class Guard:
    """Asks the dashboard's API whether this visitor may use a camera."""

    def __init__(self, api: str) -> None:
        self._api, self._known, self._lock = api.rstrip("/"), {}, threading.Lock()

    def check(self, cookie: str | None, camera_id: str, write: bool) -> None:
        if not cookie:
            raise Refused(401, "Please sign in first.")
        key = (hashlib.sha256(cookie.encode()).digest(), camera_id)
        now = time.monotonic()
        with self._lock:
            self._known = {k: v for k, v in self._known.items() if v[1] > now}
            role = self._known.get(key, (None,))[0]
        if role is None:
            try:
                role = self._get("/auth/me", cookie)["role"]
                self._get(f"/cameras/{camera_id}", cookie)
            except urllib.error.HTTPError as exc:
                raise Refused(401 if exc.code == 401 else 403, "You cannot use this camera.") from None
            except (OSError, ValueError, KeyError):
                raise Refused(503, "The dashboard could not check your sign-in.") from None
            with self._lock:
                self._known[key] = (role, now + 30)
        if write and role not in ("owner", "admin"):
            raise Refused(403, "You can watch this camera but not control it.")

    def _get(self, path: str, cookie: str) -> dict:
        request = urllib.request.Request(self._api + path, headers={"Cookie": cookie})
        with urllib.request.urlopen(request, timeout=5) as reply:
            return json.load(reply)


class _optional:
    """A feature the camera may not have must not cost the others."""

    def __init__(self, what: str) -> None:
        self._what = what

    def __enter__(self) -> None: ...

    def __exit__(self, kind, exc, _trace) -> bool:
        if kind and issubclass(kind, (OSError, RuntimeError)):
            log.info("no %s: %s", self._what, kind.__name__)
            return True
        return False


def _all(xml: str, tag: str) -> list[str]:
    return [v.strip() for v in re.findall(rf"<(?:\w+:)?{tag}(?:\s[^>]*)?>([^<]*)</", xml)]


def _flag(given: dict) -> bool:
    if not isinstance(given.get("on"), bool):
        raise Refused(422, "Say on or off.")
    return given["on"]


def _number(given: dict, key: str, low: float, high: float) -> float:
    value = given.get(key)
    if type(value) not in (int, float) or not low <= value <= high:
        raise Refused(422, f"{key} must be between {low} and {high}.")
    return float(value)
