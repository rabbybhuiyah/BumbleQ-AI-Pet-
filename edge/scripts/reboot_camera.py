"""Check the camera's RTSP backchannel and reboot the camera over ONVIF if it is wedged.

Run it from the edge/ folder with the edge venv python (it imports pet/ and agent/ from cwd):

    cd C:\\Users\\rabbybhn\\Desktop\\YTP-\\edge
    .\\.venv\\Scripts\\python.exe scripts\\reboot_camera.py             # check, reboot only if DESCRIBE fails
    .\\.venv\\Scripts\\python.exe scripts\\reboot_camera.py --force    # always reboot

Symptom it fixes: two pet instances competing for the camera's single backchannel leave the
speaker wedged — DESCRIBE with the backchannel header gets the TCP connection closed at once and
the pet logs ``could not speak: ConnectionError``. SystemReboot brings the camera back in
~25-40 s and the pet reconnects its speaker/mic on the next phrase. Keep exactly ONE pet pair
(launcher + uv python child) before running it.
"""
import base64
import datetime
import hashlib
import os
import socket
import sys
import time
import urllib.request
from urllib.parse import unquote, urlsplit
from xml.sax.saxutils import escape

sys.path.insert(0, os.getcwd())

from agent.uplink import Uplink  # noqa: E402
from pet import config  # noqa: E402
from pet.camera import _BACKCHANNEL, _Rtsp  # noqa: E402

API = "http://localhost:8010"


def camera_source() -> str:
    keys = config.load()
    cams = Uplink(API, keys["RV_DEVICE_TOKEN"]).fetch_config().cameras
    return next(c.source for c in cams if c.source and c.source.startswith("rtsp://"))


def describe(src: str) -> tuple[bool, str]:
    """DESCRIBE with the backchannel header; True when a sendonly audio track came back."""
    u = urlsplit(src)
    url = f"rtsp://{u.hostname}:{u.port or 554}{u.path}" + (f"?{u.query}" if u.query else "")
    try:
        with socket.create_connection((u.hostname, u.port or 554), 5) as sock:
            sock.settimeout(6)
            sdp = _Rtsp(sock, unquote(u.username or ""), unquote(u.password or "")).request(
                "DESCRIBE", url, _BACKCHANNEL + "Accept: application/sdp\r\n")
        return True, f"DESCRIBE ok ({len(sdp)} bytes, speaker track: {'a=sendonly' in sdp})"
    except Exception as exc:
        return False, f"DESCRIBE failed: {type(exc).__name__}: {exc}"


def reboot(src: str) -> str:
    """ONVIF SystemReboot on http://<camera-ip>/onvif/device_service (WS-Security digest)."""
    u = urlsplit(src)
    user, pw = unquote(u.username or ""), unquote(u.password or "")
    nonce = os.urandom(16)
    created = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + pw.encode()).digest()).decode()
    wsse = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-"
    xml = (
        '<?xml version="1.0"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Header>'
        f'<Security s:mustUnderstand="1" xmlns="{wsse}wssecurity-secext-1.0.xsd"><UsernameToken>'
        f"<Username>{escape(user)}</Username>"
        f'<Password Type="{wsse}username-token-profile-1.0#PasswordDigest">{digest}</Password>'
        f"<Nonce>{base64.b64encode(nonce).decode()}</Nonce>"
        f'<Created xmlns="{wsse}wssecurity-utility-1.0.xsd">{created}</Created>'
        '</UsernameToken></Security></s:Header><s:Body>'
        '<SystemReboot xmlns="http://www.onvif.org/ver10/device/wsdl"/>'
        "</s:Body></s:Envelope>"
    )
    req = urllib.request.Request(f"http://{u.hostname}/onvif/device_service", xml.encode(),
                                 {"Content-Type": "application/soap+xml"})
    with urllib.request.urlopen(req, timeout=10) as reply:
        return reply.read().decode()[:200]


def main() -> int:
    src = camera_source()
    print("camera host:", urlsplit(src).hostname, flush=True)
    ok, msg = describe(src)
    print(msg, flush=True)
    if ok and "--force" not in sys.argv:
        return 0
    print("sending SystemReboot...", flush=True)
    print(reboot(src), flush=True)
    for i in range(20):
        time.sleep(6)
        ok, msg = describe(src)
        print(f"+{(i + 1) * 6}s", msg, flush=True)
        if ok:
            return 0
    print("camera did not come back within 2 minutes", flush=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
