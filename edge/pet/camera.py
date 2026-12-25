"""The pet's body: the camera's speaker (RTSP two-way audio) and head (ONVIF PTZ)."""
from __future__ import annotations

import base64
import datetime
import hashlib
import logging
import os
import re
import socket
import struct
import threading
import time
import urllib.request
from collections.abc import Iterable
from itertools import chain
from urllib.parse import unquote, urlsplit
from xml.sax.saxutils import escape

import numpy as np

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


class Speaker:
    """Plays 8 kHz mono 16-bit PCM through the camera. One connection per phrase."""

    def __init__(self, source: str) -> None:
        u = urlsplit(source)
        self._addr = (u.hostname, u.port or 554)
        self._user, self._password = unquote(u.username or ""), unquote(u.password or "")
        self._url = f"rtsp://{u.hostname}:{u.port or 554}{u.path}" + (f"?{u.query}" if u.query else "")

    def play(self, pieces: Iterable[np.ndarray], stop: threading.Event | None = None) -> None:
        """Plays each piece as soon as it is ready, over one connection."""
        with socket.create_connection(self._addr, 5) as sock:
            sock.settimeout(5)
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
            self._send(sock, pieces, stop)
            rtsp.send("TEARDOWN", self._url, _BACKCHANNEL + session)

    @staticmethod
    def _send(sock: socket.socket, pieces: Iterable[np.ndarray], stop: threading.Event | None) -> None:
        ssrc, n, clock = int.from_bytes(os.urandom(4), "big"), 0, 0.0
        # The camera plays late and drops what is left when the connection ends, so silence goes last.
        for pcm in chain(pieces, [np.zeros(int(TAIL_SECONDS * SPEAKER_RATE), np.int16)]):
            data = mulaw(np.concatenate((pcm, np.zeros(-len(pcm) % PACKET, np.int16))))
            clock = max(clock, time.monotonic())
            for i in range(0, len(data), PACKET):
                if stop is not None and stop.is_set():
                    return
                header = struct.pack(">BBHII", 0x80, 0x80 if n == 0 else 0, n & 0xFFFF, n * PACKET, ssrc)
                packet = header + data[i:i + PACKET]
                sock.sendall(struct.pack(">cBH", b"$", 0, len(packet)) + packet)
                n, clock = n + 1, clock + PACKET / SPEAKER_RATE
                time.sleep(max(0.0, clock - time.monotonic()))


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

    def __init__(self, source: str, profile: str = "Profile000") -> None:
        u = urlsplit(source)
        self._url = f"http://{u.hostname}/onvif/ptz_service"
        self._user, self._password, self._profile = unquote(u.username or ""), unquote(u.password or ""), profile

    def turn(self, pan: float, tilt: float = 0.0, seconds: float = 0.3) -> None:
        """Turns at the given speed, -1..1, and always stops again."""
        try:
            self._call("ContinuousMove", '<Velocity><PanTilt xmlns="http://www.onvif.org/ver10/schema" '
                                         f'x="{pan:.2f}" y="{tilt:.2f}"/></Velocity>')
            time.sleep(seconds)
        finally:
            self._call("Stop", "<PanTilt>true</PanTilt><Zoom>true</Zoom>")

    def wiggle(self) -> None:
        """A happy little shake that ends where it began. Never fatal."""
        try:
            self.turn(0.4)
            self.turn(-0.4, seconds=0.6)
            self.turn(0.4)
        except (OSError, RuntimeError) as exc:
            log.warning("could not turn the head: %s", type(exc).__name__)

    def _call(self, action: str, body: str) -> str:
        nonce = os.urandom(16)
        created = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + self._password.encode()).digest()).decode()
        xml = (
            '<?xml version="1.0"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Header>'
            f'<Security s:mustUnderstand="1" xmlns="{_WSSE}wssecurity-secext-1.0.xsd"><UsernameToken>'
            f'<Username>{escape(self._user)}</Username>'
            f'<Password Type="{_WSSE}username-token-profile-1.0#PasswordDigest">{digest}</Password>'
            f'<Nonce>{base64.b64encode(nonce).decode()}</Nonce>'
            f'<Created xmlns="{_WSSE}wssecurity-utility-1.0.xsd">{created}</Created>'
            f'</UsernameToken></Security></s:Header><s:Body><{action} xmlns="http://www.onvif.org/ver20/ptz/wsdl">'
            f'<ProfileToken>{self._profile}</ProfileToken>{body}</{action}></s:Body></s:Envelope>'
        )
        request = urllib.request.Request(self._url, xml.encode(), {"Content-Type": "application/soap+xml"})
        with urllib.request.urlopen(request, timeout=6) as reply:
            return reply.read().decode()
