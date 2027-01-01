"""The pet's body: the camera's speaker (RTSP two-way audio) and head (ONVIF PTZ)."""
from __future__ import annotations

import base64
import datetime
import hashlib
import logging
import math
import os
import queue
import re
import socket
import struct
import threading
import time
import urllib.request
from collections import deque
from collections.abc import Callable, Iterable
from urllib.parse import unquote, urlsplit
from xml.sax.saxutils import escape

import numpy as np

from .motion import Motion, measured
from .mouth import mouth, shapes
from .shared import speaker_turn

log = logging.getLogger("body")
SPEAKER_RATE = 8000
PACKET = 160  # samples: 20 ms
_WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
_BACKCHANNEL = "Require: www.onvif.org/ver20/backchannel\r\n"


def _md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()


def mulaw(pcm: np.ndarray) -> bytes:
    """16-bit PCM to G.711 mu-law."""
    x = pcm.astype(np.int32)
    sign = np.where(x < 0, 0x80, 0)
    x = np.minimum(np.abs(x), 32635) + 132
    exponent = np.floor(np.log2(x)).astype(np.int32) - 7
    mantissa = (x >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa) & 0xFF).astype(np.uint8).tobytes()

TAIL_SECONDS = 1.5
STILL_SECONDS = 1.0  # the video shows a turn about half a second late


class Speaker:
    """Plays 8 kHz mono 16-bit PCM through the camera. One connection per phrase."""

    def __init__(self, source: str) -> None:
        u = urlsplit(source)
        self._addr = (u.hostname, u.port or 554)
        self._user, self._password = unquote(u.username or ""), unquote(u.password or "")
        self._url = f"rtsp://{u.hostname}:{u.port or 554}{u.path}" + (f"?{u.query}" if u.query else "")

    def play(self, pieces: Iterable[np.ndarray], stop: threading.Event | None = None,
             ended: Callable[[], None] = lambda: None) -> None:
        """Plays each piece as soon as it is ready, over one connection. Calls `ended` when the last sound has
        been sent, which can be long after the last piece was ready."""
        with speaker_turn(), socket.create_connection(self._addr, 5) as sock:
            sock.settimeout(5)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # tiny RTP packets must not wait for ACKs
            rtsp = _Rtsp(sock, self._user, self._password)
            sdp = rtsp.request("DESCRIBE", self._url, _BACKCHANNEL + "Accept: application/sdp\r\n")
            track = next((re.search(r"a=control:(\S+)", m)[1] for m in re.split(r"(?=^m=)", sdp, flags=re.M)
                          if m.startswith("m=audio") and "a=sendonly" in m), None)
            if track is None:
                raise RuntimeError("this camera has no speaker channel")
            control = track if track.startswith("rtsp://") else f"{self._url}/{track}"
            reply = rtsp.request("SETUP", control, _BACKCHANNEL + "Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n")
            session = f"Session: {re.search(r'Session: *([^;\s]+)', reply, re.I)[1]}\r\n"
            rtsp.request("PLAY", self._url, _BACKCHANNEL + session + "Range: npt=0.000-\r\n")
            try:
                self._send(sock, pieces, stop, ended)
            finally:  # also when the voice fails halfway, or the camera may keep its speaker taken
                mouth.rest()
                rtsp.send("TEARDOWN", self._url, _BACKCHANNEL + session)

    @staticmethod
    def _send(sock: socket.socket, pieces: Iterable[np.ndarray], stop: threading.Event | None,
              ended: Callable[[], None] = lambda: None) -> None:
        """Streams the audio over the RTSP connection: one 20 ms packet every tick, never a gap.

        The voice arrives slower than the speaker plays it (the first sentence takes a moment; a
        later one may still be on its way as the one before ends). The audio is therefore pulled in
        a background thread, and when nothing is waiting the tick sends silence — stopping the
        stream instead would drain the camera's buffer and every sentence would come out stuttering.
        A little silence goes at the very end too: the camera plays late and drops what is left when
        the connection closes.
        """
        ssrc, n = int.from_bytes(os.urandom(4), "big"), 0
        arriving: queue.Queue = queue.Queue()

        def fetch() -> None:
            try:
                for pcm in pieces:
                    arriving.put(pcm)
            except Exception as exc:  # handed to the sender, who stops the phrase
                arriving.put(exc)
            arriving.put(None)

        threading.Thread(target=fetch, daemon=True).start()
        quiet = b"\xff" * PACKET  # mu-law silence
        pending = bytearray()
        lips: deque[tuple[int, int]] = deque()  # the mouth shape of each waiting packet
        told = False
        ending, tail = False, int(TAIL_SECONDS * SPEAKER_RATE)  # tail: silence samples still to send
        clock = time.monotonic()
        while True:
            if stop is not None and stop.is_set():
                return
            while len(pending) < PACKET and not ending:
                try:
                    item = arriving.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    ending = True
                elif isinstance(item, Exception):
                    raise item
                else:
                    lips.extend(shapes(item, PACKET, SPEAKER_RATE))
                    pending += mulaw(np.concatenate((item, np.zeros(-len(item) % PACKET, np.int16))))
            if ending and not pending and not told:
                told = True
                ended()
            if len(pending) >= PACKET:
                data, pending = bytes(pending[:PACKET]), pending[PACKET:]
            elif ending and pending:
                data = bytes(pending) + quiet[len(pending):]
                pending.clear()
            elif not ending:
                data = quiet  # the voice is still on its way: keep the stream alive with silence
            elif tail > 0:
                data = quiet
                tail -= PACKET
            else:
                return
            header = struct.pack(">BBHII", 0x80, 0x80 if n == 0 else 0, n & 0xFFFF, n * PACKET, ssrc)
            packet = header + data
            sock.sendall(struct.pack(">cBH", b"$", 0, len(packet)) + packet)
            mouth.show(*(lips.popleft() if lips and data is not quiet else (0, 0)))
            n += 1
            clock += PACKET / SPEAKER_RATE
            delay = clock - time.monotonic()
            if delay > 0:
                time.sleep(delay)


class _Rtsp:
    def __init__(self, sock: socket.socket, user: str, password: str) -> None:
        self._sock, self._user, self._password = sock, user, password
        self._cseq, self._challenge, self._buffer = 0, None, b""

    def send(self, method: str, url: str, headers: str = "") -> None:
        self._cseq += 1
        if self._challenge:
            realm, nonce = self._challenge
            digest = _md5(f"{_md5(f'{self._user}:{realm}:{self._password}')}:{nonce}:{_md5(f'{method}:{url}')}")
            headers += (f'Authorization: Digest username="{self._user}", realm="{realm}", nonce="{nonce}", '
                        f'uri="{url}", response="{digest}"\r\n')
        self._sock.sendall(f"{method} {url} RTSP/1.0\r\nCSeq: {self._cseq}\r\n{headers}\r\n".encode())

    def request(self, method: str, url: str, headers: str = "") -> str:
        self.send(method, url, headers)
        reply = self._read()
        if " 401 " in reply.split("\r\n")[0] and not self._challenge:
            m = re.search(r'Digest realm="([^"]*)", *nonce="([^"]*)"', reply)
            if not m:
                raise RuntimeError("the camera asked for an unsupported login")
            self._challenge = m[1], m[2]
            self.send(method, url, headers)
            reply = self._read()
        status = reply.split("\r\n")[0]
        if " 200 " not in status:
            raise RuntimeError(f"camera refused {method}: {status}")
        return reply

    def _read(self) -> str:
        while b"\r\n\r\n" not in self._buffer:
            self._fill()
        end = self._buffer.index(b"\r\n\r\n") + 4
        m = re.search(rb"Content-Length: *(\d+)", self._buffer[:end], re.I)
        end += int(m[1]) if m else 0
        while len(self._buffer) < end:
            self._fill()
        reply, self._buffer = self._buffer[:end], self._buffer[end:]
        return reply.decode("latin1")

    def _fill(self) -> None:
        data = self._sock.recv(4096)
        if not data:
            raise ConnectionError("the camera closed the connection")
        self._buffer += data


class Head:
    """Turns the camera. It ignores ONVIF's relative moves, so turns are timed."""

    def __init__(self, source: str, profile: str = "Profile000", motion: Motion | None = None) -> None:
        self._source, self._profile = source, profile
        self.motion = motion or measured()
        self._turning = threading.Lock()  # one movement at a time
        self._moved_at = float("-inf")
        self.panned = 0.0  # speed times seconds, all turns together; roughly which way it looks

    def turn(self, pan: float, tilt: float = 0.0, seconds: float = 0.3) -> None:
        """Turns at the given speed, -1..1, and always stops again."""
        with self._turning:
            try:
                self._go(pan, tilt)
                time.sleep(seconds)
            finally:
                try:
                    self._stop()
                finally:
                    self._moved_at = time.monotonic()
                    self.panned += pan * seconds

    def glide(self, pan: float, tilt: float = 0.0, seconds: float = 0.3, over: float = 1.2) -> None:
        """Turns as far as turn() would, but softly: the speed swells and fades over about `over` seconds, with one stop at
        the end. A camera that knows only one speed, or was not measured, makes one plain move instead."""
        size = max(abs(pan), abs(tilt)) * seconds  # speed times seconds: how far it is
        if not size:
            return
        pace = max(0.12, 1.2 * self.motion.request_seconds)  # a new speed is sent this often
        over = min(over, size * math.pi / 2 / min(1.0, 2 * self.motion.slowest))  # slower than this it would not move
        over = max(over, size * math.pi / 2)  # and it cannot go faster than 1
        if not self.motion.glides or over < 4 * pace:
            return self.turn(pan, tilt, seconds)
        peak = size * math.pi / 2 / over
        share = [v * seconds / size for v in (pan, tilt)]  # of the peak, for each way
        with self._turning:
            begun = last = time.monotonic()
            speed = 0.0
            try:
                while (now := time.monotonic()) - begun < over:
                    middle = min(now - begun + pace / 2, over)  # the speed for the middle of this step
                    self.panned += share[0] * speed * (now - last)
                    last, speed = now, max(peak * math.sin(math.pi * middle / over), self.motion.slowest)
                    self._go(share[0] * speed, share[1] * speed)
                    time.sleep(max(0.0, min(pace, begun + over - time.monotonic()) - (time.monotonic() - now)))
            finally:
                try:
                    self._stop()
                finally:
                    self._moved_at = time.monotonic()
                    self.panned += share[0] * speed * (self._moved_at - last)

    def _go(self, pan: float, tilt: float) -> None:
        self._call("ContinuousMove", '<Velocity><PanTilt xmlns="http://www.onvif.org/ver10/schema" '
                                     f'x="{pan:.2f}" y="{tilt:.2f}"/></Velocity>')

    def _stop(self) -> None:
        """Stops, and asks once more if the camera did not answer: a head that is not stopped runs on."""
        try:
            self._call("Stop", "<PanTilt>true</PanTilt><Zoom>true</Zoom>")
        except (OSError, RuntimeError):
            self._call("Stop", "<PanTilt>true</PanTilt><Zoom>true</Zoom>")

    def still(self, ago: float = 0.0) -> bool:
        """Whether the head has been at rest long enough that the picture is, too; and was so that many seconds ago."""
        return not self._turning.locked() and time.monotonic() - self._moved_at >= STILL_SECONDS + ago

    def wiggle(self) -> None:
        """A happy little shake that ends where it began. Never fatal."""
        try:
            self.glide(0.4, seconds=0.3, over=0.6)
            self.glide(-0.4, seconds=0.6, over=0.9)
            self.glide(0.4, seconds=0.3, over=0.6)
        except (OSError, RuntimeError) as exc:
            log.warning("could not turn the head: %s", type(exc).__name__)

    def _call(self, action: str, body: str) -> str:
        return onvif(self._source, "/onvif/ptz_service", action, "http://www.onvif.org/ver20/ptz/wsdl",
                     f"<ProfileToken>{self._profile}</ProfileToken>{body}")


def onvif(source: str, path: str, action: str, namespace: str, body: str = "", timeout: float = 6) -> str:
    """One signed ONVIF request to the camera at this RTSP address."""
    u = urlsplit(source)
    user, password = unquote(u.username or ""), unquote(u.password or "")
    nonce = os.urandom(16)
    created = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()
    xml = (
        '<?xml version="1.0"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Header>'
        f'<Security s:mustUnderstand="1" xmlns="{_WSSE}wssecurity-secext-1.0.xsd"><UsernameToken>'
        f'<Username>{escape(user)}</Username>'
        f'<Password Type="{_WSSE}username-token-profile-1.0#PasswordDigest">{digest}</Password>'
        f'<Nonce>{base64.b64encode(nonce).decode()}</Nonce>'
        f'<Created xmlns="{_WSSE}wssecurity-utility-1.0.xsd">{created}</Created>'
        f'</UsernameToken></Security></s:Header><s:Body><{action} xmlns="{namespace}">{body}</{action}></s:Body></s:Envelope>'
    )
    request = urllib.request.Request(f"http://{u.hostname}{path}", xml.encode(), {"Content-Type": "application/soap+xml"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        return reply.read().decode()
