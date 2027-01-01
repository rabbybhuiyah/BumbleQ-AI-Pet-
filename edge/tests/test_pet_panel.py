import json
import urllib.error
import urllib.request

import pytest

from agent.control import Refused
from pet import settings, status
from pet.brain import Brain
from pet.lines import Lines
from pet.memory import Memory
from pet.mood import HAPPY, HURT, SLEEPY
from pet.panel import Panel
from tests.test_pet_mood import body, spoken  # noqa: F401


class Door:
    def check(self, cookie, camera_id, write):
        if cookie not in ("owner", "viewer"):
            raise Refused(401, "Please sign in first.")
        if write and cookie != "owner":
            raise Refused(403, "no")


@pytest.fixture
def panel(body, tmp_path, monkeypatch):  # noqa: F811
    pet, fake, clock = body
    pet.brain = Brain("key", post=lambda body: iter(["Ha! Hello."]), memory=Memory(tmp_path / "memory.json"))
    save = settings.save
    monkeypatch.setattr(settings, "save", lambda given: save(given, tmp_path / "pet.json"))
    return Panel(pet, "cam", Door(), lines=Lines(tmp_path / "says.json")), pet, fake


def test_orders_are_done_one_by_one_at_the_next_quiet_moment(panel):
    p, pet, fake = panel
    p.do("say", {"text": "I like  trains."})
    p.do("ask", {"text": "How are you?"})
    assert spoken(fake) == []
    pet.look_around()
    assert spoken(fake)[0][0] == "I like trains." and pet.replies == 1
    pet.look_around()
    assert [line["who"] for line in p.state()["talk"]] == ["Bumble Q", "You", "Bumble Q"]


def test_feelings_and_sleep(panel):
    p, pet, _ = panel
    for order, mood in (("scold", HURT), ("sorry", HAPPY), ("tickle", HAPPY), ("sleep", SLEEPY), ("wake", HAPPY)):
        p.do(order, {})
        pet.look_around()
        assert pet.mood.name == mood, order
    assert pet.cries == 1 and pet.taps == 1 and not pet.mood.resting


def test_moves_only_known_ways_and_never_in_privacy_mode(panel):
    p, pet, fake = panel
    p.do("move", {"text": "left"})
    pet.look_around()
    assert any(d[0] == "turn" for d in fake.did)
    with pytest.raises(Refused):
        p.do("move", {"text": "fly"})
    p._private = lambda: True
    with pytest.raises(Refused):
        p.do("move", {"text": "left"})
    assert p.state()["sees"] == []


def test_too_much_at_once_or_nonsense_is_refused(panel):
    p, _, _ = panel
    for given in ({}, {"text": " "}, {"text": 3}, {"text": "a" * 301}):
        with pytest.raises(Refused):
            p.do("say", given)
    for _ in range(3):
        p.do("tickle", {})
    with pytest.raises(Refused):
        p.do("tickle", {})
    with pytest.raises(Refused):
        p.do("explode", {})


def test_memory_can_be_taught_and_corrected(panel):
    p, _, _ = panel
    p.do("teach", {"text": "Mitu likes mangoes."})
    with pytest.raises(Refused):
        p.do("teach", {"text": "Mitu likes mangoes."})
    assert [m["fact"] for m in p.state()["memories"]] == ["Mitu likes mangoes."]
    p.do("forget", {"text": "Mitu likes mangoes."})
    assert p.state()["memories"] == []
    with pytest.raises(Refused):
        p.do("forget", {"text": "Mitu likes mangoes."})


def test_habits_change_at_once_and_bad_ones_are_not_saved(panel, tmp_path):
    p, pet, _ = panel
    p.do("settings", {"chatty": False})
    p.do("settings", {"chat_every": 120})
    pet.look_around()
    assert pet.live.now.chatty is False and pet.live.now.chat_every == 120
    for bad in ({}, {"chatty": 1}, {"chat_every": 1}, {"chat_every": float("nan")}, {"key": "x"}):
        with pytest.raises(Refused):
            p.do("settings", bad)
    assert json.loads((tmp_path / "pet.json").read_text())["chat_every"] == 120


def test_the_panel_needs_the_dashboard_and_a_sign_in(panel):
    p, pet, _ = panel
    server = status.serve(pet.state, 0, p)
    url = f"http://127.0.0.1:{server.server_address[1]}"
    home = {"Origin": "http://localhost:3000"}

    def call(path, body=None, **headers):
        try:
            with urllib.request.urlopen(urllib.request.Request(url + path, body, headers), timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as exc:
            return exc.code

    try:
        assert call("/panel.json", **home) == 401
        assert call("/panel.json", Cookie="owner") == 403
        assert call("/panel.json", Cookie="viewer", **home) == 200
        assert call("/do/tickle", b"{}", Cookie="viewer", **home) == 403
        assert call("/do/tickle", b"{}", Cookie="owner", Origin="http://evil.example") == 403
        assert call("/do/tickle", b"[]", Cookie="owner", **home) == 422
        assert call("/do/tickle", b"{}", Cookie="owner", **home) == 204
        assert pet.orders.qsize() == 1
        assert "talk" not in pet.state() and "memories" not in pet.state()
    finally:
        server.shutdown()


def test_announcements_are_kept_and_dropped(panel):
    p, _, _ = panel
    p.do("keep-line", {"text": "Dinner is  ready!"})
    p.do("keep-line", {"text": "চা খেতে এসো!"})
    assert p.state()["lines"] == ["Dinner is ready!", "চা খেতে এসো!"]
    with pytest.raises(Refused):
        p.do("keep-line", {"text": "Dinner is ready!"})
    p.do("drop-line", {"text": "Dinner is ready!"})
    assert p.state()["lines"] == ["চা খেতে এসো!"]
    with pytest.raises(Refused):
        p.do("drop-line", {"text": "Dinner is ready!"})


def test_a_dance_ends_where_it_began(panel):
    p, pet, fake = panel
    p.do("dance", {})
    pet.look_around()
    turns = [d[1:] for d in fake.did if d[0] == "turn"]
    assert len(turns) >= 6 and pet.replies == 1
    assert sum(pan * s for pan, _, s in turns) == pytest.approx(0) and sum(tilt * s for _, tilt, s in turns) == pytest.approx(0)


def test_the_new_habit_has_its_limit(panel):
    p, pet, _ = panel
    p.do("settings", {"fidget_every": 10})
    pet.look_around()
    assert pet.live.now.fidget_every == 10 and p.state()["limits"]["fidget_every"] == (4, 120)
    with pytest.raises(Refused):
        p.do("settings", {"fidget_every": 1})


def test_the_raspberry_pi_still_finds_every_field_it_reads(panel):
    p, _, _ = panel
    assert {"mood", "light", "mood_seconds", "resting", "listening", "people", "eyes", "settings", "camera", "private", "doing", "saying", "sees",
            "awake_seconds", "replies", "cries", "taps", "talk", "moods", "memories", "faces", "here", "limits"} <= set(p.state())
    assert isinstance(p.state()["memories"], list) and isinstance(p.state()["faces"], list)
    assert type(p.state()["people"]) is int  # how many it sees; who it knows is in "known"
