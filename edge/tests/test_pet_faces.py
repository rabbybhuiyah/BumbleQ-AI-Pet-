import json

import cv2
import numpy as np
import pytest

from pet import faces, main
from pet.brain import Brain
from pet.faces import Faces
from pet.memory import Memory
from test_pet_mood import body, spoken  # noqa: F401

R = np.random.default_rng(1)
RABBY, DOCTOR, GUEST = (v / np.linalg.norm(v) for v in R.standard_normal((3, 128)))
JPEG = cv2.imencode(".jpg", np.zeros((8, 8, 3), np.uint8))[1].tobytes()


@pytest.fixture
def seen(monkeypatch, tmp_path):
    """A pet's face memory, and the faces in front of it, each picture a little different."""
    clock, view = [0.0], []
    monkeypatch.setattr(faces.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(faces.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))

    def eyes(_):
        noisy = [v + R.standard_normal(128) * 0.04 for v in view]
        return [(0.5, v / np.linalg.norm(v)) for v in noisy]
    make = lambda: Faces(lambda: bytes(bytearray(JPEG)), eyes, tmp_path / "f.json")
    return make(), view, make, clock


def looks(f, n=3):
    for _ in range(n):
        f.look()
    return [name for name, _ in f.who()]


def test_knows_people_after_a_restart_but_never_guesses(seen):
    f, view, make, clock = seen
    view[:] = [RABBY]
    assert f.learn("Rabby", "রাব্বি") == "learned"
    view[:] = [DOCTOR]
    assert f.learn("Doctor", "ডক্টর") == "learned"
    f = make()
    assert looks(f) == ["Doctor"] and f.who() == [("Doctor", "ডক্টর")]
    view[:] = [GUEST, RABBY]
    assert looks(f) == ["Rabby"] and f.strangers() == 1
    clock[0] += 10  # what it saw a while ago does not count
    assert f.who() == [] and f.strangers() == 0
    assert f.forget("ডক্টর") and not f.forget("Doctor")
    view[:] = [DOCTOR]
    assert looks(make()) == []


def test_one_look_is_not_enough_to_be_sure(seen):
    f, view, _, _ = seen
    view[:] = [RABBY]
    f.learn("Rabby")
    assert looks(f, 1) == [] and looks(f, 1) == ["Rabby"]


def test_learns_only_one_clear_face(seen):
    f, view, _, _ = seen
    assert f.learn("Rabby") == "nobody"
    view[:] = [RABBY, DOCTOR]
    assert f.learn("Rabby") == "many"
    view[:] = [RABBY]
    f.learn("Rabby")
    assert f.learn("Mitu") == "Rabby"  # that face has a name already
    assert not Faces(lambda: JPEG).works


def test_another_spelling_is_the_same_person(seen):
    f, view, _, _ = seen
    view[:] = [RABBY]
    assert f.learn("Rabbi", "রাব্বি") == f.learn("Rabby", "রাব্বি") == "learned"
    assert [p["name"] for p in f._people] == ["Rabbi"] and len(f._people[0]["looks"]) == 10


def test_one_bad_look_does_not_spoil_learning_but_a_second_person_does(seen):
    f, view, make, _ = seen
    order = [RABBY, GUEST, RABBY, RABBY, RABBY, RABBY]
    f._eyes = lambda _: [(0.5, order.pop(0))]
    assert f.learn("Rabby") == "learned"
    assert not order and all(float(look @ RABBY) > 0.9 for look in f._people[0]["looks"])
    turns = [RABBY, DOCTOR] * 20
    f._eyes = lambda _: [(0.5, turns.pop(0))]
    assert f.learn("Mitu") == "blurry"


def test_a_broken_file_is_set_aside(tmp_path):
    (tmp_path / "f.json").write_text("[{")
    assert not Faces(lambda: None, lambda _: [], tmp_path / "f.json").knows_anyone
    assert (tmp_path / "f.broken.json").read_text() == "[{"


def test_only_the_published_models_are_kept(monkeypatch, tmp_path):
    import io
    monkeypatch.setattr(faces.urllib.request, "urlopen", lambda *_, **__: io.BytesIO(b"something else"))
    with pytest.raises(RuntimeError):
        faces.fetch(tmp_path)
    assert not faces.ready(tmp_path) and not list(tmp_path.iterdir())


def test_understands_a_wish_to_remember_a_face(tmp_path):
    ask = lambda answer: Brain("k", lambda _: [json.dumps(answer)], Memory(tmp_path / "m.json")).learn("remember my face")[2]
    assert ask({"learn_face": {"name": " Mitu ", "bangla": "মিতু"}}) == {"name": "Mitu", "bangla": "মিতু"}
    assert ask({"forget_face": "Mitu"}) == {"forget": "Mitu"}
    assert ask({"learn_face": {"name": ""}}) == ask({"learn_face": "Mitu"}) == ask({}) == {}


@pytest.mark.parametrize("before, words, allowed", [
    ("Hello, Rabby!", "My name is Rabby", False),
    ("Shall we play a game?", "Yes", False),
    ("I like your face!", "Yes", False),
    ("May I remember your face?", "Yes", True),
    ("আমি কি তোমার মুখটা মনে রাখতে পারি?", "হ্যাঁ", True),
    ("Hello!", "আমার মুখটা মনে রাখো", True),
    ("Hello!", "This is Mitu, remember her", True),
])
def test_never_learns_a_face_nobody_spoke_of(tmp_path, before, words, allowed):
    eager = '{"learn_face": {"name": "Rabby", "bangla": "রাব্বি"}}'
    b = Brain("k", lambda _: [eager], Memory(tmp_path / "m.json"))
    b.remember("hi", before)
    b.remember(words, "Yay!")
    assert bool(b.learn(words)[2]) is allowed


class Known:
    works = knows_anyone = True

    def __init__(self): self.names, self.how, self.asked = [], "learned", False
    def who(self): return self.names
    def strangers(self): return 1
    def unasked(self): return 0 if self.asked or self.names else 1
    def ask_one(self): self.asked = True
    def learn(self, name, bangla): return self.how
    def forget(self, name): return name == "Mitu"


def test_greets_friends_by_name_once_and_others_with_an_introduction(body):  # noqa: F811
    pet, fake, clock = body
    pet.faces = known = Known()
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    said = lambda: " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    for _ in range(3):
        clock[0] += 1
        pet.look_around()
    assert not said()  # it is still looking who it is
    known.names = [("Rabby", "রাব্বি"), ("Doctor", "ডক্টর")]
    for _ in range(20):
        clock[0] += 1
        pet.look_around()
    assert said().count("Rabby and Doctor") == 1 and "little robot pet" not in said()
    pet.heard("Bumble Q, who am I?")
    assert fake.asked["who"] == "Faces you recognise now: Rabby (রাব্বি), Doctor (ডক্টর); faces you do not know: 1"


def test_calls_out_to_a_new_person_and_invites_them_to_talk(body):  # noqa: F811
    pet, fake, clock = body
    pet.faces = Known()  # no friend known yet, one unknown face in view
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    for _ in range(8):
        clock[0] += 1
        pet.look_around()
    said = " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    assert said.count("What is your name?") == 1  # called out once, invited to talk
    assert "little robot pet" not in said  # the plain introduction is for when nobody's face is readable


def test_a_friend_is_called_by_name_not_introduced(body):  # noqa: F811
    pet, fake, clock = body
    pet.faces = known = Known()
    known.names = [("Rabby", "রাব্বি")]
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    for _ in range(8):
        clock[0] += 1
        pet.look_around()
    said = " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    assert "Rabby" in said and "What is your name?" not in said and "little robot pet" not in said


@pytest.mark.parametrize("how, wish, words, expected", [
    ("learned", {"name": "Mitu", "bangla": "মিতু"}, "remember her face", "Click! Mitu's face"),
    ("many", {"name": "Mitu", "bangla": "মিতু"}, "ওর মুখটা মনে রাখো", "Only Mitu, please"),
    ("Rabby", {"name": "Mitu", "bangla": ""}, "remember her face", "I know this face as Rabby!"),
    ("", {"forget": "Mitu"}, "forget her face", "I forgot Mitu's face"),
    ("", {"forget": "Bob"}, "forget his face", "I never learned Bob's face"),
])
def test_tells_truthfully_how_learning_a_face_went(body, how, wish, words, expected):  # noqa: F811
    pet, fake, clock = body
    pet.faces = Known()
    pet.faces.how, fake.wish = how, wish
    pet.heard(f"Bumble Q, {words}")
    fake.did.clear()
    clock[0] += 1
    pet.look_around()
    assert expected in " ".join(p[0] for p in spoken(fake))
