"""Frame-source selection: files, live URLs and local webcams."""

import cv2
import pytest

from agent import sources


class _FakeCap:
    def __init__(self, *args):
        self.args = args

    def isOpened(self) -> bool:
        return True


def test_webcam_source_opens_device_index(monkeypatch):
    monkeypatch.setattr(sources.cv2, "VideoCapture", _FakeCap)
    cap = sources._open("webcam://2")
    assert cap.args == (2, cv2.CAP_DSHOW)


def test_webcam_source_defaults_to_zero(monkeypatch):
    monkeypatch.setattr(sources.cv2, "VideoCapture", _FakeCap)
    cap = sources._open("webcam://")
    assert cap.args[0] == 0


def test_other_urls_are_passed_through(monkeypatch):
    monkeypatch.setattr(sources.cv2, "VideoCapture", _FakeCap)
    cap = sources._open("rtsp://user:pass@10.0.0.5/stream")
    assert cap.args == ("rtsp://user:pass@10.0.0.5/stream",)


def test_webcam_is_live(monkeypatch):
    assert sources.is_live("webcam://1") is True
    assert sources.is_live("clip.mp4") is False


@pytest.mark.parametrize("url, expected", [
    ("rtsp://admin:SECRET@10.0.0.5:554/cam/realmonitor?channel=1&subtype=0",
     "rtsp://***@10.0.0.5:554/cam/realmonitor?channel=1&subtype=0"),
    ("rtsp://admin:SEC/R@ET@10.0.0.5/live", "rtsp://***@10.0.0.5/live"),
    ("http://10.0.0.5/video?user=admin&password=SECRET&ch=1",
     "http://10.0.0.5/video?user=admin&password=***&ch=1"),
    ("rtsp://10.0.0.5/live", "rtsp://10.0.0.5/live"),
    ("webcam://1", "webcam://1"),
])
def test_redact_hides_passwords(url, expected):
    assert sources.redact(url) == expected


@pytest.mark.parametrize("opens", [False, True])
def test_live_frames_never_logs_the_password(monkeypatch, caplog, opens):
    class Cap:
        def isOpened(self):
            return opens

        def grab(self):
            return False

        def release(self):
            pass

    class Stop(Exception):
        pass

    def stop(_seconds):
        raise Stop

    monkeypatch.setattr(sources, "_open", lambda url: Cap())
    monkeypatch.setattr(sources.time, "sleep", stop)
    with caplog.at_level("WARNING"), pytest.raises(Stop):
        next(sources.live_frames("rtsp://admin:SECRET@10.0.0.5/live", 5.0))
    assert "10.0.0.5" in caplog.text
    assert "SECRET" not in caplog.text
