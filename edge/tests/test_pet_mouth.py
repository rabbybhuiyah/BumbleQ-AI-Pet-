"""His lips follow the sound of his voice, and the dashboard hears about it at once."""
import http.client
import threading
import time
from types import SimpleNamespace

import numpy as np

from agent.control import Refused
from pet import status
from pet.camera import PACKET, SPEAKER_RATE, Speaker
from pet.mouth import Mouth, mouth, shapes


def tone(hertz, loud=8000, seconds=0.1):
    return (np.sin(np.arange(int(SPEAKER_RATE * seconds)) * 2 * np.pi * hertz / SPEAKER_RATE) * loud).astype(np.int16)


def test_silence_shuts_the_mouth_and_a_louder_voice_opens_it_further():
    assert shapes(np.zeros(PACKET * 2, np.int16), PACKET, SPEAKER_RATE) == [(0, 0)] * 2
    soft, loud = (shapes(tone(500, n), PACKET, SPEAKER_RATE)[1][0] for n in (1000, 8000))
    assert 0 < soft < loud <= 100


def test_dark_sounds_are_round_and_bright_ones_wide():
    oo, ee = (shapes(tone(hertz), PACKET, SPEAKER_RATE)[1][1] for hertz in (400, 2600))
    assert oo < 25 and ee > 75


def test_each_packet_has_a_shape_even_an_unfinished_one():
    assert len(shapes(np.ones(PACKET + 1, np.int16), PACKET, SPEAKER_RATE)) == 2
    assert shapes(np.zeros(0, np.int16), PACKET, SPEAKER_RATE) == []


def test_who_waits_is_told_at_once():
    m = Mouth()
    threading.Timer(0.05, m.show, (40, 60)).start()
    start = time.monotonic()
    assert m.wait(0, 5) == (1, (40, 60)) and time.monotonic() - start < 1
    m.show(40, 60)
    assert m.wait(1, 0.01) == (1, (40, 60))  # the same shape is no news


def test_the_mouth_moves_with_the_packets_that_are_sent(monkeypatch):
    shown, sent = [], []
    monkeypatch.setattr(mouth, "show", lambda *shape: shown.append(shape))
    monkeypatch.setattr("pet.camera.TAIL_SECONDS", 0.04)
    Speaker._send(SimpleNamespace(sendall=sent.append), iter([tone(500)]), None)
    talking = [i for i, (opened, _) in enumerate(shown) if opened]
    assert len(shown) == len(sent) and len(talking) == 5 and shown[-1] == (0, 0)


def test_the_page_gets_shapes_live_but_only_when_signed_in():
    def check(cookie, write):
        if cookie != "viewer":
            raise Refused(401, "Please sign in first.")

    server = status.serve(dict, 0, SimpleNamespace(check=check, face=lambda: ("speaking", "happy")))

    def ask(**headers):
        line = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        line.request("GET", "/face", headers=headers)
        return line.getresponse()

    try:
        home = {"Origin": "http://localhost:3000"}
        assert ask(**home).status == 401 and ask(Cookie="viewer").status == 403
        page = ask(Cookie="viewer", **home)
        assert page.status == 200 and page.readline().endswith(b" speaking happy\n") and page.readline() == b"\n"
        mouth.show(70, 30)
        assert page.readline() == b"data: 70 30 speaking happy\n"
    finally:
        mouth.rest()
        server.shutdown()


def test_he_still_knows_his_old_short_name_even_when_it_is_written_as_a_word():
    from pet.ears import called

    assert all(map(called, ("Q", "Hey Q, sing!", "Queue, tell me a joke", "hi cue", "Bumble Q")))
    assert not any(map(called, ("We waited in the queue", "Queue up for the bus", "Rescue the cat")))


def test_he_knows_his_name_and_a_wish_after_it():
    from pet.ears import called, only_name

    assert all(map(called, ("Q", "Bumble Q", "Hey Q, sing!", "কিউ, কেমন আছো?", "বাম্বল কিউ")))
    assert all(map(only_name, ("Q", "Hey Q!", "Bumble Q", "Bumblebee", "কিউ", "বাম্বল কিউ")))
    assert not any(map(only_name, ("Q, sing", "Q stop", "Hello Q", "Bumble Q, dance", "কিউ, গান গাও")))
