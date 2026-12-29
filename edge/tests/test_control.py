"""Camera controls from the dashboard: who may use them, what they send, and privacy mode."""

import json
import threading
import time
import urllib.error
import urllib.request

import numpy as np
import pytest

from agent import control, liveview, sources
from agent.control import CameraControl, Guard, Refused
from pet import camera as body
from pet import shared as shared_module
from pet.shared import Shared, SpeakerBusy, speaker_turn

PAGE = "http://localhost:3000"
SOURCE = "rtsp://admin:SECRET@10.0.0.5/live"
SERVICES = "".join(f"<tds:Service><tds:Namespace>{n}</tds:Namespace><tds:XAddr>http://9.9.9.9/onvif/{p}</tds:XAddr></tds:Service>"
                   for n, p in ((control.MEDIA, "media"), (control.PTZ, "ptz_service"), (control.IMAGING, "imaging")))
ANSWERS = {
    "GetServices": SERVICES,
    "GetNodes": "<tt:AuxiliaryCommands>tt:WhiteLight|On</tt:AuxiliaryCommands><tt:AuxiliaryCommands>tt:WhiteLight|Off</tt:AuxiliaryCommands>",
    "GetVideoSources": '<trt:VideoSources token="V0"></trt:VideoSources>',
    "GetOptions": "<tt:IrCutFilterModes>ON</tt:IrCutFilterModes><tt:IrCutFilterModes>OFF</tt:IrCutFilterModes><tt:IrCutFilterModes>AUTO</tt:IrCutFilterModes>",
    "GetImagingSettings": "<tt:IrCutFilter>AUTO</tt:IrCutFilter>",
}


class Everyone:
    def check(self, cookie, camera_id, write):
        if not cookie:
            raise Refused(401, "sign in")
        if write and cookie == "viewer":
            raise Refused(403, "no")


@pytest.fixture
def rig(monkeypatch, tmp_path):
    asked, turns, played = [], [], []

    def onvif(source, path, action, namespace, body="", timeout=6):
        asked.append((path, action, body))
        return ANSWERS.get(action, "")

    monkeypatch.setattr(control, "onvif", onvif)
    monkeypatch.setattr(control.Head, "turn", lambda self, *a: turns.append(a))
    monkeypatch.setattr(control.Speaker, "play", lambda self, pieces, stop=None: played.append(np.concatenate(list(pieces))))
    state = Shared(tmp_path / "c.json")
    live = liveview.LiveCamera(SOURCE, lambda: state.private("cam"))
    c = CameraControl("cam", SOURCE, state, live.seen)
    server = liveview.serve({"cam": live}, 0, {"cam": c}, Everyone())

    def call(path, given=None, raw=None, origin=PAGE, cookie="owner", method=None):
        data = raw if raw is not None else json.dumps(given).encode() if given is not None else None
        headers = {k: v for k, v in (("Origin", origin), ("Cookie", cookie)) if v}
        r = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{path}", data, headers, method=method)
        try:
            with urllib.request.urlopen(r, timeout=5) as reply:
                return reply.status, reply.read(), reply.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers

    call.asked, call.turns, call.played, call.shared, call.control = asked, turns, played, state, c
    yield call
    server.shutdown()
    server.server_close()


def test_only_a_signed_in_dashboard_page_may_control(rig):
    move = {"pan": 0.5, "tilt": 0, "seconds": 0.3}
    assert rig("/control/cam/move", move, origin="http://evil.example")[0] == 403
    assert rig("/control/cam/move", move, origin=None)[0] == 403
    assert rig("/control/cam/move", move, cookie=None)[0] == 401
    assert rig("/control/cam/move", move, cookie="viewer")[0] == 403
    assert rig("/control/other/move", move)[0] == 404
    assert rig("/control/cam/state", origin="http://evil.example")[0] == 403
    assert rig.turns == []
    status, _, headers = rig("/control/cam/move", move)
    assert status == 204 and rig.turns == [(0.5, 0.0, 0.3)]
    assert headers["Access-Control-Allow-Origin"] == PAGE
    assert rig("/control/cam/move", method="OPTIONS")[0] == 204
    assert rig("/control/cam/move", method="OPTIONS", origin="http://evil.example")[0] == 403


@pytest.mark.parametrize("given", [{}, {"pan": 2, "tilt": 0, "seconds": 0.3}, {"pan": 0, "tilt": 0, "seconds": 60},
                                   {"pan": "1", "tilt": 0, "seconds": 0.3}, {"pan": float("nan"), "tilt": 0, "seconds": 0.3}, [1]])
def test_refuses_nonsense(rig, given):
    assert rig("/control/cam/move", given)[0] == 422 and rig.turns == []


def test_offers_and_uses_what_the_camera_has(rig):
    state = json.loads(rig("/control/cam/state")[1])
    assert state["can"] == {"move": True, "talk": True, "listen": True, "light": True, "night": ["auto", "day", "night"]}
    assert state["night"] == "auto" and state["reachable"] and not state["private"]
    assert "SECRET" not in json.dumps(state)
    assert rig("/control/cam/night", {"mode": "night"})[0] == rig("/control/cam/light", {"on": True})[0] == 204
    sent = {a: (p, b) for p, a, b in rig.asked}
    assert sent["SetImagingSettings"][0] == "/onvif/imaging" and ">OFF</IrCutFilter>" in sent["SetImagingSettings"][1]
    assert "WhiteLight|On" in sent["SendAuxiliaryCommand"][1]


@pytest.mark.parametrize("maker", ["IMOU", "LC"])
def test_knows_that_imou_has_night_vision_backwards(rig, monkeypatch, maker):
    monkeypatch.setitem(ANSWERS, "GetDeviceInformation", f"<tds:Manufacturer>{maker}</tds:Manufacturer>")
    monkeypatch.setitem(ANSWERS, "GetImagingSettings", "<tt:IrCutFilter>ON</tt:IrCutFilter>")
    state = json.loads(rig("/control/cam/state")[1])
    assert state["night"] == "night" and state["can"]["night"] == ["auto", "day", "night"]
    rig("/control/cam/night", {"mode": "night"})
    assert ">ON</IrCutFilter>" in rig.asked[-1][2]


def test_does_not_offer_what_the_camera_lacks(rig, monkeypatch):
    monkeypatch.setitem(ANSWERS, "GetNodes", "")
    monkeypatch.setitem(ANSWERS, "GetOptions", "")
    can = json.loads(rig("/control/cam/state")[1])["can"]
    assert can["light"] is False and can["night"] == [] and can["move"]
    assert rig("/control/cam/light", {"on": True})[0] == 404


def test_an_offline_camera_says_so(rig, monkeypatch):
    def gone(*_a, **_k):
        raise urllib.error.URLError("gone")

    monkeypatch.setattr(control, "onvif", gone)
    assert json.loads(rig("/control/cam/state")[1])["reachable"] is False
    assert rig("/control/cam/move", {"pan": 1, "tilt": 0, "seconds": 0.3})[0] == 503


def test_talks_and_sounds_the_siren(rig):
    words = np.arange(800, dtype="<i2")
    assert rig("/control/cam/talk", raw=words.tobytes())[0] == 204
    assert np.array_equal(rig.played[0], words)
    assert rig("/control/cam/talk", raw=b"\0" * (31 * 16000))[0] == 422
    assert rig("/control/cam/siren", {"on": True})[0] == 204
    end = time.monotonic() + 3
    while len(rig.played) < 2 and time.monotonic() < end:
        time.sleep(0.01)
    assert len(rig.played[1]) == control.SIREN_SECONDS * 8000 and np.abs(rig.played[1].astype(int)).max() > 20000


def test_privacy_mode_stops_picture_sound_and_control(rig):
    assert rig("/control/cam/privacy", {"on": True})[0] == 204
    assert rig("/live/cam.jpg")[0] == 503
    assert rig("/control/cam/listen")[0] == rig("/control/cam/talk", raw=b"\0\0")[0] == 409
    assert rig("/control/cam/move", {"pan": 1, "tilt": 0, "seconds": 0.3})[0] == 409
    assert json.loads(rig("/control/cam/state")[1])["private"] is True
    assert Shared(rig.shared._path).private("cam")  # also after a restart
    assert rig("/control/cam/privacy", {"on": False})[0] == 204 and not rig.shared.private("cam")
    end = time.monotonic() + 3
    while len(rig.turns) < 2 and time.monotonic() < end:
        time.sleep(0.01)
    assert sorted(t[1] for t in rig.turns) == [-1.0, 1.0]  # lens down, then up again


def test_the_pet_does_not_take_the_panel_for_a_touch(rig, monkeypatch):
    assert not rig.shared.disturbed("cam")
    rig("/control/cam/night", {"mode": "night"})
    assert rig.shared.disturbed("cam") and rig.shared.may_move("cam")
    later = time.time() + 7
    monkeypatch.setattr(shared_module.time, "time", lambda: later)
    assert not rig.shared.disturbed("cam")


def test_an_unreadable_file_means_private(tmp_path):
    s = Shared(tmp_path / "c.json")
    assert not s.private("cam") and s.may_move("cam") and s.tracking("cam") == "talking"
    s.set("cam", steered_at=time.time())
    assert not s.may_move("cam") and s.private("cam") is False
    (tmp_path / "c.json").write_text("{ broken")
    assert s.private("cam") and Shared(tmp_path / "c.json").private("cam")


def test_frames_stop_and_the_camera_closes_in_privacy_mode(monkeypatch):
    private, closed, opened = [False], [], []
    monkeypatch.setattr(sources.time, "sleep", lambda _: private.__setitem__(0, False))

    def frames():
        opened.append(1)
        try:
            yield from (range(3) if len(opened) > 1 else iter(int, 1))
        finally:
            closed.append(1)

    reading = sources.unless_private(frames, lambda: private[0])
    assert next(reading) == 0
    private[0] = True
    assert list(reading) == [0, 1, 2] and len(opened) == len(closed) == 2


def test_the_speaker_is_never_used_twice_at_once(tmp_path):
    path, inside = tmp_path / "s.lock", threading.Event()
    with speaker_turn(path=path):
        with pytest.raises(SpeakerBusy):
            with speaker_turn(0.1, path):
                pass

        def wait() -> None:
            with speaker_turn(3, path):
                inside.set()

        other = threading.Thread(target=wait, daemon=True)
        other.start()
        assert not inside.wait(0.2)
    assert inside.wait(3)
    other.join(3)


def test_another_program_waits_for_the_speaker_too(tmp_path):
    import subprocess
    import sys
    code = ("import sys;from pathlib import Path;from pet.shared import speaker_turn\n"
            "with speaker_turn(5,Path(sys.argv[1])): print('mine',flush=True); sys.stdin.readline()")
    other = subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "s.lock")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert other.stdout.readline().strip() == "mine"
        with pytest.raises(SpeakerBusy), speaker_turn(0.2, tmp_path / "s.lock"):
            pass
    finally:
        other.communicate("\n", timeout=10)
    with speaker_turn(1, tmp_path / "s.lock"):
        pass


def test_the_guard_asks_the_dashboard(monkeypatch):
    asked = []

    def get(self, path, cookie):
        asked.append(path)
        if cookie == "stranger" and path.startswith("/cameras"):
            raise urllib.error.HTTPError(path, 404, "", {}, None)
        return {"role": "viewer" if cookie == "viewer" else "owner"}

    monkeypatch.setattr(Guard, "_get", get)
    g = Guard("http://api")
    g.check("owner", "cam", True)
    g.check("owner", "cam", True)
    assert asked == ["/auth/me", "/cameras/cam"]
    g.check("viewer", "cam", False)
    for cookie, write in (("viewer", True), ("stranger", False), (None, False)):
        with pytest.raises(Refused):
            g.check(cookie, "cam", write)


def test_onvif_keeps_the_password_out_of_the_request(monkeypatch):
    sent = []

    class Reply:
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def read(self): return b"ok"

    monkeypatch.setattr(body.urllib.request, "urlopen", lambda r, timeout: sent.append(r) or Reply())
    assert body.onvif(SOURCE, "/onvif/x", "Do", "ns", "<a/>") == "ok"
    assert sent[0].full_url == "http://10.0.0.5/onvif/x" and b"SECRET" not in sent[0].data and b'<Do xmlns="ns"><a/></Do>' in sent[0].data
