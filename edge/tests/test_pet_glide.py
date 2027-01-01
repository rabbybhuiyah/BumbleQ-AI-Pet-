"""Smooth and frequent head movement that always stops, spares the motor and leaves him able to feel taps."""
import json
import math
import random
import re

import pytest

from pet import camera, follow, idle
from pet.camera import Head
from pet.motion import Motion, measured
from pet.mood import ALERT, CURIOUS, HAPPY, SLEEPY
from test_pet_mood import body, spoken  # noqa: F401


@pytest.fixture
def head(monkeypatch):
    """A head on a made-up clock. head.sent holds (when, what, pan, tilt)."""
    clock = [100.0]
    monkeypatch.setattr(camera.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(camera.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    head = Head("rtsp://a:b@10.0.0.5/x", motion=Motion(glides=True, slowest=0.05, request_seconds=0.1))
    head.sent, head.fails, head.clock = [], set(), clock

    def call(action, body):
        clock[0] += 0.05
        x, y = (map(float, re.search(r'x="(\S+)" y="(\S+)"', body).groups()) if action == "ContinuousMove" else (0, 0))
        head.sent.append((clock[0], action, x, y))
        if len(head.sent) in head.fails:
            raise OSError
    head._call = call
    return head


def went(sent):
    return sum(x * (after[0] - at) for (at, _, x, _), after in zip(sent, sent[1:]))


def test_a_glide_swells_and_fades_with_one_stop(head):
    head.glide(0.5, seconds=0.4, over=1.6)
    speeds = [x for _, action, x, _ in head.sent if action == "ContinuousMove"]
    top = speeds.index(max(speeds))
    assert len(speeds) >= 8 and 0 < top < len(speeds) - 1
    assert speeds[:top + 1] == sorted(speeds[:top + 1]) and speeds[top:] == sorted(speeds[top:], reverse=True)
    assert max(b - a for a, b in zip([0, *speeds], speeds)) < 0.1  # no jerks
    assert [a for _, a, *_ in head.sent].count("Stop") == 1 and head.sent[-1][1] == "Stop"
    assert went(head.sent) == pytest.approx(0.2, rel=0.2) and head.panned == pytest.approx(0.2, rel=0.2)


def test_a_glide_there_and_back_ends_where_it_began(head):
    head.glide(0.5, 0.2, 0.4)
    head.glide(-0.5, -0.2, 0.4)
    assert head.panned == pytest.approx(0, abs=0.01)


@pytest.mark.parametrize("fails", [{1}, {4}])
def test_a_failed_glide_still_stops(head, fails):
    head.fails = fails
    with pytest.raises(OSError):
        head.glide(0.5, seconds=0.4)
    assert head.sent[-1][1] == "Stop" and not head._turning.locked()


def test_a_stop_that_got_lost_is_sent_again(head):
    head.glide(0.5, seconds=0.4)
    head.fails = {len(head.sent) * 2}
    head.glide(0.5, seconds=0.4)
    assert [a for _, a, *_ in head.sent][-2:] == ["Stop", "Stop"]


@pytest.mark.parametrize("motion", [Motion(), Motion(glides=False, slowest=0.3)])
def test_a_camera_with_one_speed_makes_one_plain_move(head, motion):
    head.motion = motion
    head.glide(0.5, seconds=0.4)
    assert [a for _, a, *_ in head.sent] == ["ContinuousMove", "Stop"] and head.sent[0][2] == 0.5


def test_never_asks_for_a_speed_too_low_to_move(head):
    head.motion = Motion(True, 0.2, 0.1)
    head.glide(0.5, seconds=0.35, over=3.0)
    assert min(x for _, a, x, _ in head.sent if a == "ContinuousMove") >= 0.2


def test_what_was_measured_is_read_and_nonsense_is_not(tmp_path):
    file = tmp_path / "c.json"
    assert measured(file) == Motion() and not Motion().glides
    file.write_text(json.dumps({"motion": {"glides": True, "slowest": 0.1, "request_seconds": 0.08}}))
    assert measured(file) == Motion(True, 0.1, 0.08)
    for bad in ('{"motion": {"glides": 1, "slowest": 0.1, "request_seconds": 0.1}}', '{"motion": {"glides": true, "slowest": 9, "request_seconds": 0.1}}', "[]", "x"):
        file.write_text(bad)
        assert measured(file) == Motion()


def test_moves_often_when_awake_and_rarely_when_sleepy():
    for mood in (HAPPY, CURIOUS, ALERT):
        i = idle.Idle(0, random.Random(1))
        assert not i.due(3.9, mood) and i.due(8, mood)
    assert not idle.Idle(0).due(100, SLEEPY)
    assert not idle.Idle(0).due(20, HAPPY, every=60) and idle.Idle(0).due(80, HAPPY, every=60)


def test_always_keeps_still_long_enough_to_feel_a_tap(body, tmp_path):  # noqa: F811
    pet, fake, clock = body
    (tmp_path / "pet.json").write_text('{"chatty": false, "fidget_every": 4}')
    moves = []
    fake.seen = {"objects": [], "people": [[0.4, 0.25, 0.6, 0.95]]}  # alone it would fall asleep

    def glide(*how, **_):
        moves.append(clock[0])
        clock[0] += 1.5
    fake.glide = glide
    for _ in range(300):
        clock[0] += 0.5
        pet.look_around()
    ends = [m + 1.5 for m in moves]
    gaps = [b - a for a, b in zip(ends, moves[1:]) if b - a > 0.01]
    assert len(gaps) > 15 and min(gaps) >= idle.STILL_GAP


def test_never_twice_the_same_and_not_against_the_end():
    i = idle.Idle(0, random.Random(2))
    picks = [i.pick(HAPPY, watching=False) for _ in range(60)]
    assert all(a is not b for a, b in zip(picks, picks[1:]))
    assert all(i.pick(HAPPY, False, end=1)[0][0] <= 0 for _ in range(60))
    assert all(i.pick(HAPPY, False, end=-1)[0][0] >= 0 for _ in range(60))


@pytest.mark.parametrize("change", ["privacy", "resting", "fidget", "talking", "turning"])
def test_when_it_must_not_fidget(body, tmp_path, change):  # noqa: F811
    pet, fake, clock = body
    (tmp_path / "pet.json").write_text(json.dumps({"chatty": False, "idle_motion": change != "fidget"}))
    if change == "privacy":
        pet.may_move = lambda: False
    if change == "resting":
        pet.mood.rest(clock[0])
    fake.talking, fake.is_still = change == "talking", change != "turning"
    for _ in range(60):
        clock[0] += 1
        pet.look_around()
    assert not [d for d in fake.did if d[0] == "turn"]


def test_small_tilts_between_sentences_never_look_away(body):  # noqa: F811
    pet, fake, clock = body
    pet.heard("Bumble Q, hello")
    fake.did.clear()
    for _ in range(40):
        clock[0] += 1
        pet.look_around()
    turns = [d for d in fake.did if d[0] == "turn"]
    assert len(turns) >= 6 and all(pan == 0 for _, pan, _, _ in turns)


def test_leaves_the_end_of_its_reach_alone_longer_each_time(monkeypatch):
    monkeypatch.setattr(follow.threading.Thread, "start", lambda self: None)
    f = follow.Follower(None, lambda: {})
    right, left, now = (0.5, 0.0, 0.3), (-0.5, 0.0, 0.3), 0.0
    waits = []
    for _ in range(7):
        f._pushed(right, False, now)
        waits.append(f._stuck_until - now)
        now = f._stuck_until
    assert waits == [12, 24, 48, 96, 192, 300, 300] and f.end() == 1
    assert f._blocked(right, now - 1) and not f._blocked(left, now - 1)  # the other way is still free
    f._pushed(left, True, now)
    assert f.end() == 0 and not f._blocked(right, now)


def test_a_wiggle_ends_where_it_began(head):
    head.wiggle()
    assert head.panned == pytest.approx(0, abs=0.02) and math.isfinite(head.panned) and head.sent[-1][1] == "Stop"


def test_what_the_measurements_mean():
    from pet.measure import lateness, verdict
    obeys = {0.1: 20, 0.2: 60, 0.35: 110, 0.5: 156}
    assert verdict(obeys, swell=80, slow=45, request=0.08) == Motion(True, 0.1, 0.08)
    assert not verdict(obeys, swell=46, slow=45, request=0.08).glides  # ignores a new speed on the way
    assert not verdict({0.1: 150, 0.2: 155, 0.35: 150, 0.5: 156}, 150, 150, 0.08).glides  # one speed only
    assert verdict({0.1: 0, 0.2: 0, 0.35: 110, 0.5: 156}, 80, 0, 0.08).slowest == 0.35
    assert verdict({0.1: 0, 0.2: 0, 0.35: 0, 0.5: 0}, 0, 0, 0.0) == Motion(False, 0.5, 0.02)
    hum = [(t / 10, 0.003) for t in range(0, 100)]
    assert lateness(hum, 3, 5) is None
    assert lateness(sorted(hum + [(5.6, 0.1), (5.62, 0.1)]), 3, 5) == pytest.approx(0.62)
