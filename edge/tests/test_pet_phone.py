"""The button on his head: one tap, two taps, three taps, and being sorry."""
import random

import numpy as np
import pytest

from pet import ears, phone, shake
from pet.ears import GATHER, RATE, Tapped
from pet.mood import ANNOYED, ANNOYED_SECONDS, CURIOUS, HAPPY, SLEEPY, Mood
from pet.phone import Phone
from test_pet_mood import body, spoken  # noqa: F401
from test_pet_people import Room

BLOCK = 1024
QUIET, KNOCK = 0.003, 0.5


@pytest.fixture
def listening(monkeypatch):
    monkeypatch.setattr(ears.threading.Thread, "start", lambda self: None)
    return ears.Ears("x")


def counted(e, levels):
    return [t for level in levels
            if (t := e._count(None if level is None else np.full(BLOCK, level, np.float32))) is not None]


def test_counts_taps_that_follow_each_other(listening):
    long = [QUIET] * (int(GATHER * RATE / BLOCK) + 3)
    for taps in (1, 2, 3, 5):
        found = counted(listening, [QUIET] * 5 + ([KNOCK] + [QUIET] * 4) * taps + long)
        assert [t.count for t in found] == [taps]
        assert found[0].ago >= GATHER
    found = counted(listening, [QUIET] * 5 + [KNOCK] + long + [KNOCK] + long)
    assert [t.count for t in found] == [1, 1]  # too far apart to belong together
    assert counted(listening, long + [0.4] * 8 + long) == []  # speech


def test_taps_are_not_lost_when_he_starts_to_speak(listening):
    found = counted(listening, [QUIET] * 5 + ([KNOCK] + [QUIET] * 4) * 2 + [None])
    assert [t.count for t in found] == [2]


def test_the_jolt_may_be_as_old_as_the_first_tap():
    import time
    s = shake.Shake("http://127.0.0.1:1", "cam", watch=False)
    s.saw(time.monotonic() - 1.4, 0.5)
    assert not s.felt(0.22, wait=0)[0] and s.felt(0.22, wait=0, ago=1.2)[0]


def test_one_tap_is_a_phone_call(body):  # noqa: F811
    pet, fake, _ = body
    pet.touched(1, 0.8)
    assert pet.mood.name == HAPPY and pet.taps == 1
    tilts = [d for d in fake.did if d[0] == "turn"]
    assert sum(t * s for _, _, t, s in tilts) == pytest.approx(0) and len(tilts) == 2  # it holds a phone, and puts it down


def test_he_says_the_name_of_someone_he_knows(body):  # noqa: F811
    pet, fake, _ = body
    pet.phone = Phone(random.Random(3))
    pet.faces = Room(["Rabby"])
    pet.phone._rng.random = lambda: 0.99  # no pretend call
    pet.touched()
    assert "Rabby" in " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    pet.faces = Room(["Rabby"], strangers=1)  # it could have been the other one
    fake.did.clear()
    pet.touched()
    assert "Rabby" not in " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))


def test_two_taps_annoy_him_and_time_calms_him(body):  # noqa: F811
    pet, fake, clock = body
    pet.touched(2, 1.0)
    assert pet.mood.name == ANNOYED and not pet.mood.sulking and pet.taps == 2
    assert any(line in phone.COMPLAINTS[0] for line in [" ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))])
    pet.mood.enjoyed(clock[0])
    assert pet.mood.name == ANNOYED  # talking on is not a sorry
    pet.mood.update(clock[0] + ANNOYED_SECONDS)
    assert pet.mood.name == CURIOUS


def test_double_taps_make_him_grumpier_each_time():
    p = Phone(random.Random(1))
    assert [p.tapped(2, t).grumpy for t in (0, 30, 60, 90)] == [1, 2, 3, 4]
    assert p.tapped(2, 60).line in phone.COMPLAINTS[2]
    assert p.tapped(2, 1000).grumpy == 1  # left alone for a while
    p.tapped(2, 1010)
    p.calmed()
    assert p.tapped(2, 1020).grumpy == 1


def test_three_taps_and_he_sulks_until_someone_is_sorry(body):  # noqa: F811
    pet, fake, clock = body
    pet.touched(3, 1.5)
    assert pet.mood.sulking and "Beep, beep, beep" in spoken(fake)[1][0]
    away = [d for d in fake.did if d[0] == "turn"]
    assert len(away) == 1 and away[0][1] != 0
    fake.did.clear()
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    for _ in range(200):
        clock[0] += 1
        pet.look_around()
    assert not fake.did and pet.mood.sulking  # he does not look at anyone, or start a chat
    pet.heard("Bumble Q, what is the time?")
    assert ("follow", 0) in fake.did and pet.mood.sulking  # he still answers, with his back turned
    pet.touched(1)
    assert pet.mood.sulking
    fake.did.clear()
    clock[0] += 100
    pet.heard("sorry")
    back = [d for d in fake.did if d[0] == "turn"]
    assert pet.mood.name == HAPPY and not pet.mood.sulking and back[0][1] == -away[0][1]


def test_he_turns_away_from_the_end_of_his_reach(body):  # noqa: F811
    pet, fake, _ = body
    fake.end = lambda: 1
    pet.touched(3)
    assert [d for d in fake.did if d[0] == "turn"][0][1] < 0


def test_asleep_he_has_a_voicemail_and_sleeps_on(body):  # noqa: F811
    pet, fake, clock = body
    clock[0] += 361
    pet.look_around()
    pet.touched(1)
    assert pet.mood.name == SLEEPY and pet.awake_until == 0
    assert any(part in " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple)) for part in ("Leave a snack", "call back"))


def test_pretend_calls_come_now_and_then_and_vary():
    p = Phone(random.Random(5))
    replies = [p.tapped(1, t) for t in range(400)]
    calls = [r for r in replies if r.kind == "call"]
    assert 60 < len(calls) < 140
    assert all(a.line != b.line for a, b in zip(replies, replies[1:]))
    assert {r.line for r in calls} == {line for lines in phone.CALLERS.values() for line in lines}
    assert p.tapped(1, 0, call=True).kind == "call"


def test_a_sulk_ends_with_a_nap():
    m = Mood(0, sleepy_after=300)
    m.annoyed(10, sulk=True)
    m.update(200)
    assert m.sulking and m.name == ANNOYED
    m.update(311)
    assert m.name == SLEEPY and not m.sulking


def test_his_own_words_do_not_forgive_him():
    from pet.ears import comforting, echo
    for line in phone.SULKING:
        for n in (1, 2):
            tail = " ".join(line.rstrip(".").split()[-n:])
            assert not comforting(tail) or echo(tail, line, since=1.0)


def test_no_voice_line_gets_too_long():
    assert all(len(line.split()) <= 40 for line in phone.EVERY)


def test_the_dashboard_can_tap_and_ring(body):  # noqa: F811
    from agent.control import Refused
    from pet.panel import Panel
    from test_pet_panel import Door
    pet, fake, _ = body
    p = Panel(pet, "cam", Door())
    for what, given in (("tap", {"text": "2"}), ("tap", {"text": "3"}), ("sorry", {}), ("ring", {})):
        p.do(what, given)
        pet.look_around()
    assert pet.taps == 6 and pet.mood.name == HAPPY
    for bad in ("0", "9", "x"):
        with pytest.raises(Refused):
            p.do("tap", {"text": bad})
