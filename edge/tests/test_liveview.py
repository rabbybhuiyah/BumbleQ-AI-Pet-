"""Local live view: frames on demand, only for pages opened on this computer."""

import time
import urllib.error
import urllib.request

import numpy as np
import pytest

from agent import liveview
from agent.detector import CLASS_NAMES


class _Cap:
    opened = 0
    released = 0

    def __init__(self, *_):
        type(self).opened += 1

    def isOpened(self):
        return True

    def grab(self):
        time.sleep(0.01)
        return True

    def retrieve(self):
        return True, np.zeros((1080, 1920, 3), np.uint8)

    def release(self):
        type(self).released += 1


@pytest.fixture
def server(monkeypatch):
    _Cap.opened = _Cap.released = 0
    monkeypatch.setattr(liveview, "_open", _Cap)
    monkeypatch.setattr(liveview, "IDLE_SECONDS", 0.3)
    s = liveview.serve({"cam-1": liveview.LiveCamera("rtsp://admin:SECRET@10.0.0.5/live")}, port=0)
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()
    s.server_close()


def _get(url, **headers):
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5)


def test_serves_jpeg_and_closes_camera_when_nobody_watches(server):
    assert _Cap.opened == 0  # nothing is opened until someone looks
    for _ in range(3):
        r = _get(f"{server}/live/cam-1.jpg?t=1")
        assert r.headers["Content-Type"] == "image/jpeg"
        assert r.headers["Cache-Control"] == "no-store"
        assert r.read()[:2] == b"\xff\xd8"
    assert _Cap.opened == 1
    deadline = time.time() + 3
    while _Cap.released == 0 and time.time() < deadline:
        time.sleep(0.05)
    assert _Cap.released == 1
    assert _get(f"{server}/live/cam-1.jpg").status == 200  # and reopens


@pytest.mark.parametrize("path, headers, status", [
    ("/live/other.jpg", {}, 404),
    ("/", {}, 404),
    ("/live/cam-1.jpg", {"Sec-Fetch-Site": "cross-site"}, 403),
    ("/live/cam-1.jpg", {"Host": "evil.example"}, 403),
])
def test_refuses_unknown_cameras_and_other_sites(server, path, headers, status):
    with pytest.raises(urllib.error.HTTPError) as e:
        _get(server + path, **headers)
    assert e.value.code == status
    assert _Cap.opened == 0


def test_only_listens_on_this_computer():
    s = liveview.serve({}, port=0)
    try:
        assert s.server_address[0] == "127.0.0.1"
    finally:
        s.shutdown()
        s.server_close()


def test_names_confident_objects_and_drops_stale_boxes(monkeypatch):
    labels = []
    put = liveview.cv2.putText
    monkeypatch.setattr(liveview.cv2, "putText", lambda f, text, *a: (labels.append(text), put(f, text, *a)))
    cam = liveview.LiveCamera("x")
    chair, table = CLASS_NAMES.index("chair"), CLASS_NAMES.index("table")
    cam.set_objects(np.array([
        [100, 100, 300, 500, 0.9, 0], [900, 100, 1100, 500, 0.45, 0],
        [1300, 300, 1500, 700, 0.45, chair], [600, 600, 900, 900, 0.25, table],
    ], np.float32), 1920, 1080)
    frame = np.zeros((1080, 1920, 3), np.uint8)
    cam._draw_objects(frame)
    assert labels == ["Person 90%", "Chair 45%"]
    assert frame[300, 100].any()
    monkeypatch.setattr(liveview, "BOX_SECONDS", -1.0)
    stale = np.zeros_like(frame)
    cam._draw_objects(stale)
    assert not stale.any()


def test_class_names_match_the_model():
    assert len(CLASS_NAMES) == len(set(CLASS_NAMES)) == 80
    assert (CLASS_NAMES[0], CLASS_NAMES[56], CLASS_NAMES[60], CLASS_NAMES[79]) == ("person", "chair", "table", "toothbrush")


def test_lists_what_it_sees(server):
    assert _get(f"{server}/live/cam-1.json").read() == b'{"objects": [], "people": []}'
    assert _Cap.opened == 0
