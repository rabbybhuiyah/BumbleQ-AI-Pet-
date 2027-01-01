"""People by name: known after a restart, asked politely, and never guessed."""
import json

import numpy as np
import pytest

from pet import main, meet
from pet.people import People
from pet.speakers import UNSURE, Voices
from test_pet import _voices
from test_pet_faces import DOCTOR, GUEST, RABBY, looks, seen  # noqa: F401
from test_pet_mood import body, spoken  # noqa: F401


@pytest.mark.parametrize("answer, name", [
    ("Rabby", "Rabby"), ("rabby.", "Rabby"), ("I am Rabby.", "Rabby"), ("I'm Rabby!", "Rabby"), ("Call me Rabby", "Rabby"),
    ("You can call me Rabby", "Rabby"), ("My name is Rabby", "Rabby"), ("Hi, my name is Rabby Bhuiyan.", "Rabby Bhuiyan"),
    ("It's Mitu", "Mitu"), ("Hello! I am Mitu", "Mitu"), ("No, it is Robi", "Robi"), ("No, Robi", "Robi"), ("not Robbie, Rabby", "Rabby"),
    ("রাব্বি", "রাব্বি"), ("আমি রাব্বি", "রাব্বি"), ("আমার নাম মিতু।", "মিতু"), ("আমাকে মিতু বলে ডাকো", "মিতু"), ("হ্যালো, আমার নাম মিতু", "মিতু"),
    ("I am hungry", None), ("I am busy now", None), ("What?", None), ("Rabby?", None), ("yes", None), ("Who are you?", None), ("I am going home", None),
    ("I will not tell you", None), ("আমি ভালো আছি", None), ("আমার নাম কি?", None), ("তুমি কে?", None), ("না", None), ("Bumble Q", None),
    ("The weather is nice in Dhaka today", None), ("", None),
])
def test_a_name_in_an_answer(answer, name):
    assert meet.name_in(answer) == name


@pytest.mark.parametrize("words, yes", [
    ("Yes", True), ("Yes, that's right", True), ("sure, why not", True), ("no problem", True), ("হ্যাঁ", True), ("হ্যাঁ পারো", True), ("ঠিক আছে", True),
    ("No", False), ("no, not right", False), ("please don't", False), ("না", False), ("ভুল", False), ("the train is late", None), ("হ্যালো", None),
])
def test_yes_and_no(words, yes):
    assert meet.said_yes(words) is yes


def talk(*turns):
    """What he says and does for each (words, voice) in turn."""
    m, out = meet.Meeting(0.0), []
    for words, voice in turns:
        out.append(None if m.over(1.0) else m.hears(words, voice, voice == UNSURE, 1.0))
    return m, out


def test_keeps_someone_only_after_two_yeses():
    m, out = talk(("I am Rabby", "Voice 1"), ("yes", UNSURE), ("Yes, you may", "Voice 1"))
    assert out == [("right", ""), ("keep", "use"), ("kept", "keep")] and m.name == "Rabby" and m.voice == "Voice 1"
    assert talk(("Rabby", "Voice 1"), ("yes", "Voice 1"), ("no thanks", "Voice 1"))[1][-1] == ("not kept", "stop")


def test_a_correction_is_said_back_again():
    m, out = talk(("Robi", "Voice 1"), ("No, Rabby", "Voice 1"), ("Yes", "Voice 1"))
    assert out == [("right", ""), ("right", ""), ("keep", "use")] and m.name == "Rabby"
    assert talk(("Robi", "Voice 1"), ("No", "Voice 1"), ("Rabby", "Voice 1"))[1] == [("right", ""), ("again", ""), ("right", "")]


def test_nobody_answers_for_somebody_else():
    _, out = talk(("Rabby", "Voice 1"), ("yes", "Voice 1"), ("yes", "Voice 2"))
    assert out[-1] is None


def test_a_child_needs_a_grown_up():
    _, out = talk(("I am Mitu. I am 6 years old", "Voice 1"), ("yes", "Voice 1"), ("yes", "Voice 1"), ("yes", UNSURE), ("Yes, sure", "Voice 2"))
    assert out == [("right", ""), ("grown-up", "use"), None, None, ("kept", "keep")]
    _, out = talk(("Mitu", "Voice 1"), ("yes", "Voice 1"), ("yes, I am a kid", "Voice 1"), ("no", "Voice 2"))
    assert out[2:] == [("grown-up", ""), ("not kept", "stop")]


def test_other_talk_is_not_an_answer_and_he_gives_up():
    m, out = talk(("Can you see the clock", "Voice 1"), ("I am going home", "Voice 1"), ("Rabby", "Voice 1"))
    assert out == [None, None, None] and m.over(1.0)
    assert not meet.Meeting(0.0).over(meet.WAITS) and meet.Meeting(0.0).over(meet.WAITS + 1)


def test_records_survive_a_restart_and_can_be_forgotten(tmp_path):
    file = tmp_path / "people.json"
    p = People(file)
    p.met("Rabby", "রাব্বি")
    p.keep_voice("Rabby", np.array([3.0, 4.0]))
    p.met("Mitu")
    p = People(file)
    assert p.voices()["Rabby"] == pytest.approx([0.6, 0.8]) and list(p.voices()) == ["Rabby"]
    assert p.find("রাব্বি")["name"] == "Rabby" and [(x["name"], x["voice"]) for x in p.all()] == [("Rabby", True), ("Mitu", False)]
    assert p.forget("rabby") and not p.forget("rabby")
    assert "0.6" not in file.read_text() and [x["name"] for x in People(file).all()] == ["Mitu"]
    file.write_text('[{"name": 3}]')
    assert People(file).all() == [] and (tmp_path / "people.broken.json").exists()


def test_a_voice_is_known_by_name_after_a_restart(monkeypatch, tmp_path):
    voices, clip = _voices(monkeypatch)
    assert voices.who(clip([1, 0, 0]), "hello") == "Voice 1" and not voices.named("Voice 1")
    people = People(tmp_path / "p.json")
    people.keep_voice("Rabby", voices.name("Voice 1", "Rabby", keep=True))
    again = Voices(voices._embed, People(tmp_path / "p.json").voices())
    assert again.who(clip([1, 0.1, 0]), "hello") == "Rabby"
    assert again.who(clip([1, 0, 0]), "My name is Batman.") == "Rabby"  # a joke does not rename a friend
    assert again.who(clip([0, 1, 0]), "hello") == "Voice 2"
    assert again.forget("Rabby") and not again.named("Rabby")


class Room:
    """Faces in front of him, for the tests: friends by name, and strangers."""
    works = knows_anyone = True

    def __init__(self, friends=(), strangers=0): self.friends, self.new, self.asked, self.learned = list(friends), strangers, 0, []
    def who(self): return [(n, n) for n in self.friends]
    def strangers(self): return self.new
    def unasked(self): return max(0, self.new - self.asked)
    def ask_one(self): self.asked += 1
    def known(self): return []
    def learn(self, name, bangla): self.learned.append(name); return "learned"
    def forget(self, name): return name in self.friends


class Ear:
    """Voices with labels chosen by the test."""

    def __init__(self, label): self.label, self.names = label, {}
    def who(self, phrase, text): return self.names.get(self.label, self.label)
    def named(self, label): return label in self.names.values()

    def name(self, label, name, keep=False):
        self.names[next((k for k, v in self.names.items() if v == label), label)] = name
        return np.array([1.0, 0.0])


@pytest.fixture
def home(body, tmp_path):  # noqa: F811
    pet, fake, clock = body
    pet.known, pet.voices = People(tmp_path / "people.json"), Ear("Voice 1")
    pet.live.now.__dict__["chatty"] = False
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}

    def wait(seconds):
        for _ in range(seconds):
            clock[0] += 1
            pet.look_around()
    said = lambda: " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    return pet, fake, clock, wait, said


def test_gets_to_know_a_new_person(home):
    pet, fake, clock, wait, said = home
    pet.faces = Room(strangers=1)
    wait(2)
    assert "What is your name?" not in said()  # one glimpse is not enough
    wait(8)
    assert said().count("What is your name?") == 1
    pet.heard("I am Rabby")
    assert "Rabby" in said() and "right" in said() and not pet.known.all()
    pet.heard("Yes")
    assert "May I remember your face and voice?" in said() and not pet.known.voices() and not pet.faces.learned
    pet.heard("Yes, you may")
    assert pet.faces.learned == ["Rabby"] and list(pet.known.voices()) == ["Rabby"]
    assert not [d for d in fake.did if d[0] == "reply"]  # none of this went to the brain as a question


def test_after_a_no_the_name_is_only_for_this_visit(home):
    pet, fake, clock, wait, said = home
    pet.faces = Room(strangers=1)
    wait(10)
    for words in ("Mitu", "yes", "No"):
        pet.heard(words)
    assert pet.known.all() == [] and pet.faces.learned == [] and pet.voices.who(None, "") == "Mitu"
    wait(300)
    assert said().count("What is your name?") == 1  # once per visit


def test_does_not_ask_while_people_talk_or_when_resting(home):
    pet, fake, clock, wait, said = home
    pet.faces, fake.answer = Room(strangers=1), None
    for _ in range(20):
        pet.voices_at = clock[0]
        pet.greet_by = None
        wait(1)
    assert "What is your name?" not in said()
    pet.mood.rest(clock[0])
    wait(60)
    assert "What is your name?" not in said()


def test_several_strangers_are_asked_one_at_a_time(home):
    pet, fake, clock, wait, said = home
    pet.faces = Room(strangers=2)
    wait(12)
    assert said().count("What is your name?") == 1
    wait(120)
    assert said().count("What is your name?") == 2


def test_an_unanswered_question_does_not_swallow_other_talk(home):
    pet, fake, clock, wait, said = home
    pet.faces = Room(strangers=1)
    wait(10)
    pet.heard("Bumble Q, how are you?")
    assert ("reply", "Bumble Q, how are you?") in [d[:2] for d in fake.did if d[0] == "reply"]
    pet.heard("Bumble Q, turn left")
    assert any(d[0] == "turn" for d in fake.did)


def test_a_voice_gets_the_name_of_the_face_only_when_he_is_sure(home):
    pet, fake, clock, wait, said = home
    pet.faces, pet.people = Room(["Rabby"]), 1
    for _ in range(main.JOINED - 1):
        pet.heard("Bumble Q, hello")
        assert fake.asked["voice"] == "Voice 1"
    pet.heard("Bumble Q, hello")
    assert fake.asked["voice"] == "Rabby" and not pet.known.voices()
    wait(1)
    assert "May I remember your voice too" in said()
    pet.heard("yes")
    assert list(pet.known.voices()) == ["Rabby"]


@pytest.mark.parametrize("friends, strangers, people", [(["Rabby", "Mitu"], 0, 2), (["Rabby"], 1, 2), (["Rabby"], 0, 2), ([], 1, 1)])
def test_no_name_is_guessed_when_more_people_are_there(home, friends, strangers, people):
    pet, fake, *_ = home
    pet.faces, pet.people = Room(friends, strangers), people
    for _ in range(10):
        pet.heard("Bumble Q, hello")
    assert fake.asked["voice"] == "Voice 1"


def test_a_voice_heard_with_two_different_faces_stays_nameless(home):
    pet, fake, *_ = home
    pet.people = 1
    for n in range(12):
        pet.faces = Room(["Rabby" if n % 3 else "Mitu"])
        pet.heard("Bumble Q, hello")
    assert fake.asked["voice"] == "Voice 1"


def test_the_same_stranger_is_not_asked_twice(seen):  # noqa: F811
    f, view, _, clock = seen
    view[:] = [GUEST, DOCTOR]
    looks(f)
    assert f.unasked() == 2
    f.ask_one()
    looks(f)
    assert f.unasked() == 1
    f.ask_one()
    view[:] = [GUEST]
    looks(f)
    assert f.unasked() == 0
    clock[0] += 4000
    looks(f)
    assert f.unasked() == 1  # another visit


def test_prints_are_kept_out_of_git():
    from pathlib import Path
    ignored = (Path(__file__).resolve().parents[2] / ".gitignore").read_text()
    assert all(line in ignored for line in ("edge/pet-people*", "edge/pet-faces*", "edge/pet-memory*", "edge/pet-talks*"))
