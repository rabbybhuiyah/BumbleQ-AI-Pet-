"""Live view for the dashboard, served only to browsers on this computer.

Frames go straight from the camera to the local browser; nothing is uploaded or
stored. A camera is opened when someone starts watching and closed soon after
they stop, on its own connection so that watching never disturbs the metrics.
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

import cv2
import numpy as np

from .control import CameraControl, Guard, Refused
from .detector import CLASS_NAMES
from .sources import _open, redact
from pet.shared import SpeakerBusy

log = logging.getLogger("liveview")
MAX_FPS = 30.0
MAX_WIDTH = 1920
JPEG_QUALITY = 90
PERSON = CLASS_NAMES.index("person")
MIN_PERSON_SCORE = 0.5  # same confidence the tracker needs before it counts someone
MIN_OBJECT_SCORE = 0.3
BOX_SECONDS = 1.0  # boxes older than this no longer match the picture
# BGR, light enough for black text. The first, green, is only for people.
COLOURS = ((80, 220, 60), (255, 200, 80), (80, 200, 255), (220, 160, 255), (120, 240, 240), (255, 180, 200), (160, 200, 255))
IDLE_SECONDS = 10.0
RETRY_SECONDS = 2.0
WAIT_SECONDS = 12.0
MAX_BODY = 600_000
DASHBOARDS = tuple(os.environ.get("RV_DASHBOARDS", "http://localhost:3000 http://127.0.0.1:3000").split())


class LiveCamera:
    def __init__(self, source: str, private: Callable[[], bool] = lambda: False) -> None:
        self._source, self._private = source, private
        self._changed = threading.Condition()
        self._jpeg = b""
        self._seq = 0
        self._last_request = 0.0
        self._running = False
        self._objects = np.zeros((0, 6), np.float32)
        self._objects_at = float("-inf")

    def set_objects(self, objects: np.ndarray, width: int, height: int) -> None:
        """What the detector just recognised: x1, y1, x2, y2 in pixels, score, class."""
        needed = np.where(objects[:, 5] == PERSON, MIN_PERSON_SCORE, MIN_OBJECT_SCORE)
        objects = objects[objects[:, 4] >= needed] / np.array([width, height, width, height, 1, 1], np.float32)
        with self._changed:
            self._objects, self._objects_at = objects, time.monotonic()

    def seen(self) -> dict[str, list]:
        """What is in view now: every object's name, and people's boxes in 0..1."""
        with self._changed:
            fresh = time.monotonic() - self._objects_at <= BOX_SECONDS
            objects = self._objects if fresh else self._objects[:0]
        return {"objects": [CLASS_NAMES[int(cls)] for cls in objects[:, 5]],
                "people": objects[objects[:, 5] == PERSON, :4].round(4).tolist()}

    def _draw_objects(self, frame: np.ndarray) -> None:
        with self._changed:
            if time.monotonic() - self._objects_at > BOX_SECONDS:
                return
            objects = self._objects
        h, w = frame.shape[:2]
        for x1, y1, x2, y2, score, cls in objects:
            a = (max(int(x1 * w), 0), max(int(y1 * h), 0))
            b = (min(int(x2 * w), w - 1), min(int(y2 * h), h - 1))
            colour = COLOURS[0 if cls == PERSON else 1 + int(cls) % (len(COLOURS) - 1)]
            cv2.rectangle(frame, a, b, colour, 3)
            text = f"{CLASS_NAMES[int(cls)].capitalize()} {score:.0%}"
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)
            x = max(min(a[0], w - tw - 12), 0)
            y = max(a[1] - th - 16, 0)  # above the box, or inside it at the top edge
            cv2.rectangle(frame, (x, y), (x + tw + 12, y + th + 16), colour, -1)
            cv2.putText(frame, text, (x + 6, y + th + 7), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2, cv2.LINE_AA)

    def next_jpeg(self) -> bytes | None:
        """The next new frame, or None if the camera gives none in time or privacy mode is on."""
        if self._private():
            return None
        with self._changed:
            self._last_request = time.monotonic()
            if not self._running:
                self._running = True
                threading.Thread(target=self._read, daemon=True).start()
            seq = self._seq
            if self._changed.wait_for(lambda: self._seq != seq, WAIT_SECONDS):
                return self._jpeg
            return None

    def _watched(self) -> bool:
        with self._changed:
            if time.monotonic() - self._last_request > IDLE_SECONDS or self._private():
                self._running = False
            return self._running

    def _read(self) -> None:
        while self._watched():
            cap = _open(self._source)
            try:
                last = 0.0
                while cap.isOpened() and self._watched():
                    if not cap.grab():
                        break
                    now = time.monotonic()
                    if now - last < 1.0 / MAX_FPS:
                        continue
                    ok, frame = cap.retrieve()
                    if not ok:
                        continue
                    last = now
                    self._publish(frame)
            except Exception:
                log.exception("live view of %s failed", redact(self._source))
            finally:
                cap.release()
            if not self._running:
                return
            log.warning("live view of %s interrupted, reconnecting", redact(self._source))
            time.sleep(RETRY_SECONDS)

    def _publish(self, frame) -> None:
        if self._private():
            return
        h, w = frame.shape[:2]
        if w > MAX_WIDTH:
            frame = cv2.resize(frame, (MAX_WIDTH, int(h * MAX_WIDTH / w)), interpolation=cv2.INTER_AREA)
        self._draw_objects(frame)
        ok, jpeg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if ok:
            with self._changed:
                self._jpeg = jpeg.tobytes()
                self._seq += 1
                self._changed.notify_all()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let two agents share the port silently.
    allow_reuse_address = os.name != "nt"


class _Server6(_Server):
    address_family = socket.AF_INET6


def serve(cameras: dict[str, LiveCamera], port: int, controls: dict[str, CameraControl] | None = None,
          guard: Guard | None = None) -> ThreadingHTTPServer:
    """Serves /live/<camera id>.jpg and /control/<camera id>/... on the loopback interface, in the background."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 30

        def do_GET(self) -> None:
            # Other websites open in the same browser must not reach the camera.
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("localhost", "127.0.0.1") or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.send_error(403)
            path = unquote(urlsplit(self.path).path)
            if path.startswith("/control/"):
                return self._control(path, write=False)
            name, _, kind = path.removeprefix("/live/").rpartition(".")
            camera = cameras.get(name) if path.startswith("/live/") else None
            if camera is None or kind not in ("jpg", "json"):
                return self.send_error(404)
            if kind == "json":
                content_type, body = "application/json", json.dumps(camera.seen()).encode()
            else:
                content_type, body = "image/jpeg", camera.next_jpeg()
            if body is None:
                return self.send_error(503, "camera not available")
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                self.close_connection = True  # the viewer left

        def do_OPTIONS(self) -> None:
            self._answer(204 if self._from_dashboard() else 403)

        def do_POST(self) -> None:
            self._control(unquote(urlsplit(self.path).path), write=True)

        def _from_dashboard(self) -> bool:
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("localhost", "127.0.0.1") and self.headers.get("Origin") in DASHBOARDS

        def _control(self, path: str, write: bool) -> None:
            """/control/<id>/state and /listen to read; /talk and the other actions to change something."""
            try:
                if not self._from_dashboard() or guard is None:
                    raise Refused(403, "Open the dashboard on this computer.")
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 <= size <= MAX_BODY:
                    self.close_connection = True
                    raise Refused(413, "That is too long.")
                body = self.rfile.read(size)
                name, _, action = path.removeprefix("/control/").partition("/")
                guard.check(self.headers.get("Cookie"), name, write)
                control = (controls or {}).get(name)
                if control is None:
                    raise Refused(404, "This camera is not running here. Restart the camera agent if it is new.")
                if not write:
                    return self._listen(control) if action == "listen" else self._answer(200, control.state())
                if action == "talk":
                    control.talk(body)
                else:
                    given = json.loads(body or b"{}")
                    if not isinstance(given, dict):
                        raise ValueError
                    control.do(action, given)
                self._answer(204)
            except Refused as exc:
                self._answer(exc.status, {"detail": str(exc)})
            except ValueError:
                self._answer(422, {"detail": "I could not read that."})
            except SpeakerBusy:
                self._answer(409, {"detail": "Bumble Q is talking. Try again in a moment."})
            except (OSError, RuntimeError) as exc:
                log.warning("camera control %s failed: %s", path.rpartition("/")[2], type(exc).__name__)
                self._answer(503, {"detail": "The camera did not do it. It may be offline."})

        def _listen(self, control: CameraControl) -> None:
            sound = control.listen()
            try:
                first = next(sound, None)
                if first is None:
                    raise Refused(503, "No sound from the camera.")
                self.close_connection = True
                self.send_response(200)
                self._headers("application/octet-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    self.wfile.write(first)
                    for part in sound:
                        self.wfile.write(part)
                except OSError:
                    pass  # the listener left, or the camera did
            finally:
                sound.close()

        def _headers(self, content_type: str | None) -> None:
            if content_type:
                self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Vary", "Origin")
            if self.headers.get("Origin") in DASHBOARDS:
                self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                self.send_header("Access-Control-Allow-Credentials", "true")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")

        def _answer(self, status: int, given: dict | None = None) -> None:
            body = b"" if given is None else json.dumps(given).encode()
            self.send_response(status)
            self._headers("application/json" if body else None)
            if status != 204:
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                self.close_connection = True

        def log_message(self, *_args) -> None:
            pass  # one line per frame would flood the log

    server = _Server(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        # "localhost" is tried as ::1 first; on Windows a refusal there costs 2 s per connection.
        server6 = _Server6(("::1", server.server_address[1]), Handler)
        threading.Thread(target=server6.serve_forever, daemon=True).start()
    except OSError as exc:
        log.info("live view has no IPv6 listener: %s", exc)
    return server
