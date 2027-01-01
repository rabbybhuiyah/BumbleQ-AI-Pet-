"""A very good memory: by person, searched when asked, kept private, and forgotten on request."""
import json
from datetime import date

import numpy as np
import pytest

from agent.control import Refused
from pet import brain, main
from pet.brain import Brain
from pet.memory import MOST, Memory, Talks, day_in
from pet.people import People
from test_pet_mood import body, spoken  # noqa: F401
from test_pet_panel import Door
from test_pet_people import Ear, Room

PEOPLE = [("Rabby", "রাব্বি"), ("Mitu", "মিতু")]


def memory(tmp_path, *facts, **more):
    m = Memory(tmp_path / "m.json", lambda: PEOPLE, **more)
    m.change(list(facts))
    return m


def told(m, words, present=(), speaker="", alone=False):
    return [f["fact"] for _, f in m.select(words, list(present), speaker, alone)[0]]


def test_the_old_memory_moves_over_without_loss(tmp_path):
    file = tmp_path / "m.json"
    old = [{"fact": f"Old fact number {n}.", "since": "2026-12-01"} for n in range(108)]
    file.write_text(json.dumps(old), encoding="utf-8")
    m = Memory(file, lambda: PEOPLE)
    assert m.facts() == old
    m.change([{"fact": "Mitu likes mangoes.", "who": "Mitu", "kind": "like"}])
    assert [f["fact"] for f in m.facts()][:108] == [f["fact"] for f in old] and len(m.facts()) == 109
    assert json.loads((tmp_path / "m.before-people.json").read_text(encoding="utf-8")) == old
    m.change(["Another one."])
    assert json.loads((tmp_path / "m.before-people.json").read_text(encoding="utf-8")) == old  # the copy stays as it was


def test_sends_only_what_fits(tmp_path):
    m = memory(tmp_path, *[f"The shelf holds box {n}." for n in range(60)], *[{"fact": f"Mitu owns toy {n}.", "who": "Mitu"} for n in range(5)],
               {"fact": "Rabby likes biryani.", "who": "Rabby", "kind": "like"}, "Always call the cat Mini.")
    here = told(m, "good morning", ["Rabby"], "Rabby")
    assert "Rabby likes biryani." in here and "Always call the cat Mini." in here
    assert not any("Mitu" in f for f in here) and len(here) <= 12
    assert "Mitu owns toy 3." in told(m, "what does Mitu have?", ["Rabby"], "Rabby")
    assert "The shelf holds box 7." in told(m, "do you remember box 7?")
    assert "Rabby likes biryani." in told(m, "রাব্বি কী পছন্দ করে?")  # asked in Bangla


def test_says_when_a_search_found_nothing(tmp_path):
    m = memory(tmp_path, "The cat is called Mini.")
    assert m.select("Do you remember my exam?")[1] and not m.select("Do you remember the cat?")[1] and not m.select("hello")[1]
    sent = []
    b = Brain("k", lambda body: (sent.append(body), ["No!"])[1], m)
    list(b.talk("Do you remember my exam?", []))
    assert "found nothing about this" in sent[-1]["messages"][-1]["content"]


def test_private_facts_are_only_for_their_owner_alone(tmp_path):
    secret = "Mitu is scared of the dark."
    m = memory(tmp_path, {"fact": secret, "who": "Mitu", "private": True})
    assert secret in told(m, "what am I scared of?", ["Mitu"], "Mitu", alone=True)
    for present, speaker, alone in ((["Rabby"], "Rabby", True), (["Mitu", "Rabby"], "Mitu", False), ([], "", False), (["Mitu"], "", True)):
        assert secret not in told(m, "Do you remember what Mitu is scared of?", present, speaker, alone)


def test_everything_about_me(tmp_path):
    m = memory(tmp_path, *[{"fact": f"Mitu knows song {n}.", "who": "Mitu"} for n in range(40)])
    assert len(told(m, "What do you know about me?", ["Mitu"], "Mitu")) == 40


def test_doubles_are_merged_but_opposites_are_not(tmp_path):
    m = memory(tmp_path, "The owner likes tea.")
    assert m.change(["the owner likes  TEA", "Owner likes the tea.", "Owner really likes tea"]) == []
    assert len(m.change(["The owner dislikes tea.", "Rabby likes Mitu.", "Mitu likes Rabby."])) == 3


def test_when_full_old_unused_facts_go_but_names_and_birthdays_stay(tmp_path):
    m = memory(tmp_path, {"fact": "Mitu's birthday is 12 May.", "who": "Mitu", "kind": "birthday"}, "The friend is called Doctor.",
               *[f"Small fact {n}." for n in range(MOST - 2)])
    m.select("small fact 0")  # needed today
    m.change([f"New fact {n}." for n in range(20)])
    kept = [f["fact"] for f in m.facts()]
    assert len(kept) == MOST and "Mitu's birthday is 12 May." in kept and "The friend is called Doctor." in kept
    assert "New fact 19." in kept and "Small fact 0." in kept and "Small fact 20." not in kept


@pytest.mark.parametrize("fact", ["The password is mango123.", "My card is 4111 1111 1111 1111.", "Rabby's PIN code is 4455.", "পাসওয়ার্ড হলো আম"])
def test_secrets_are_never_kept(tmp_path, fact):
    assert memory(tmp_path, fact).facts() == []


def test_health_is_kept_only_when_clearly_asked(tmp_path):
    answer = json.dumps({"remember": [{"fact": "Mitu is allergic to nuts.", "who": "Mitu", "health": True}]})
    b = Brain("k", lambda body: [answer], Memory(tmp_path / "m.json"))
    assert b.learn("I am allergic to nuts", "Mitu")[0] == []
    assert b.learn("Please remember that I am allergic to nuts", "Mitu")[0] == ["Mitu is allergic to nuts."]


def test_a_correction_replaces_the_right_fact_among_many(tmp_path):
    m = memory(tmp_path, *[f"The shelf holds box {n}." for n in range(60)], "Mitu's favourite fruit is mango.")

    def post(body):
        listed = body["messages"][1]["content"].split("REMEMBERED:\n")[1].split("\n\nTALK")[0].splitlines()
        number = next(line.split(".")[0] for line in listed if "mango" in line)
        return [json.dumps({"remember": ["Mitu's favourite fruit is lichu."], "forget": [int(number)]})]
    Brain("k", post, m).learn("No, Mitu's favourite fruit is lichu", confidence=0.8)
    facts = [f["fact"] for f in m.facts()]
    assert "Mitu's favourite fruit is lichu." in facts and "Mitu's favourite fruit is mango." not in facts and len(facts) == 61


def test_days_in_facts():
    assert day_in({"fact": "Exam.", "on": "2027-01-04"}) == "2027-01-04" and day_in({"fact": "Mitu's birthday is 12 May."}) == "05-12"
    assert day_in({"fact": "Rabby was born on March 3rd."}) == "03-03" and day_in({"fact": "He came on 3 March."}) == ""


def test_brings_up_a_birthday_or_a_plan_once(tmp_path):
    m = memory(tmp_path, {"fact": "Mitu's birthday is 12 May.", "who": "Mitu", "kind": "birthday", "on": "05-12"},
               {"fact": "Rabby has an exam.", "who": "Rabby", "kind": "plan", "on": "2027-01-04"})
    assert m.bring_up(["Rabby"], date(2027, 1, 3)) is None
    number, words = m.bring_up(["Rabby"], date(2027, 1, 5))
    assert "exam" in words and m.bring_up(["Mitu"], date(2027, 1, 5)) is None
    m.brought_up(number, date(2027, 1, 5))
    assert m.bring_up(["Rabby"], date(2027, 1, 5)) is None
    number, words = m.bring_up([], date(2027, 5, 12))
    m.brought_up(number, date(2027, 5, 12))
    assert "birthday" in words and m.bring_up([], date(2027, 5, 12)) is None and m.bring_up([], date(2028, 5, 12))


def test_at_most_one_such_thing_in_a_talk(tmp_path):
    today = date.today().isoformat()[5:]
    m = memory(tmp_path, {"fact": "It is Mitu's birthday.", "kind": "birthday", "on": today}, {"fact": "It is Robi's birthday.", "kind": "birthday", "on": today})
    sent = []
    b = Brain("k", lambda body: (sent.append(body["messages"][-1]["content"]), ["Yay!"])[1], m)
    for _ in range(3):
        list(b.talk("hello", []))
    assert ["bring this up once" in s for s in sent] == [True, False, False]


def test_the_last_talk_and_summaries_survive_a_restart(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(brain.time, "monotonic", lambda: clock[0])
    file, sent = tmp_path / "t.json", []
    answers = ["Good luck!", '{"summary": "Rabby is nervous about his exam."}', "Hi!", "Hi!", "Hello Mitu!"]
    new = lambda: Brain("k", lambda body: (sent.append(body["messages"]), [answers.pop(0)])[1], Memory(tmp_path / "m.json"), Talks(file))
    list(new().talk("my exam is on Monday", [], voice="Rabby", present=["Rabby"]))
    b = new()  # restarted in the middle of the talk
    assert b._history[0]["content"] == "[Rabby] my exam is on Monday" and not b.talk_ended()
    clock[0] += brain.TALK_ENDS
    assert b.talk_ended() and b.summarise() == "Rabby is nervous about his exam." and not b.talk_ended()
    assert b.summarise() == ""  # only once
    b = new()
    list(b.talk("hello", [], voice="Rabby", present=["Rabby"]))
    assert "nervous about his exam" in sent[-1][0]["content"]
    clock[0] += brain.TALK_ENDS
    list(b.talk("hello", [], voice="Mitu", present=["Mitu"]))
    assert "exam" not in str(sent[-1])  # somebody else does not hear about that talk


def test_a_failed_summary_is_tried_again(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(brain.time, "monotonic", lambda: clock[0])
    b = Brain("k", lambda body: ["not json"], Memory(tmp_path / "m.json"))
    b.remember("hello", "Hi!")
    clock[0] += brain.TALK_ENDS
    with pytest.raises(ValueError):
        b.summarise()
    assert not b.talk_ended()
    clock[0] += brain.TALK_ENDS
    assert b.talk_ended()


def test_who_the_owner_is_is_never_guessed(tmp_path):
    likes = {"fact": "The owner likes tea."}
    assert memory(tmp_path, "The owner is called Rabby.").whose(likes) == "Rabby"
    m = memory(tmp_path, "The owner's name is Trina.")  # now two facts disagree
    assert m.whose(likes) == ""
    assert Memory(tmp_path / "m.json", lambda: PEOPLE, lambda: "Mitu").whose(likes) == "Mitu"


@pytest.fixture
def home(body, tmp_path):  # noqa: F811
    pet, fake, clock = body
    pet.known, pet.voices = People(tmp_path / "people.json"), Ear("Voice 1")
    pet.voices.forget = lambda name: bool(pet.voices.names.pop("Voice 1", None))
    pet.known.met("Rabby", "রাব্বি")
    pet.known.met("Mitu", "মিতু")
    pet.known.keep_voice("Rabby", np.array([1.0, 0.0]))
    m = Memory(tmp_path / "m.json", lambda: [(p["name"], p["bn"]) for p in pet.known.all()])
    m.change([{"fact": "Rabby likes tea.", "who": "Rabby"}, "রাব্বি works in Dhaka.", {"fact": "Mitu likes mangoes.", "who": "Mitu"}, "The cat is Mini."])
    pet.brain = Brain("k", lambda body: ["{}"] if "response_format" in body else ["Hi!"], m, Talks(tmp_path / "t.json"))
    pet.brain.talks.add("Rabby told a joke.", ["Rabby"])
    pet.faces = Room(["Rabby"])
    pet.faces.forget = lambda name: pet.faces.friends == [name] and not pet.faces.friends.clear()
    said = lambda: " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    return pet, fake, clock, said


def test_forget_me_removes_everything_after_a_yes(home, tmp_path):
    pet, fake, clock, said = home
    pet.voices.names["Voice 1"] = "Rabby"
    pet.heard("Bumble Q, forget everything about me")
    assert "Are you sure?" in said() and len(pet.brain.memory.facts()) == 4
    pet.heard("Yes")
    assert [f["fact"] for f in pet.brain.memory.facts()] == ["Mitu likes mangoes.", "The cat is Mini."]
    assert pet.brain.talks.all() == [] and not pet.known.voices() and [p["name"] for p in pet.known.all()] == ["Mitu"] and not pet.faces.friends
    for file in tmp_path.glob("*.json"):
        assert "Rabby" not in file.read_text(encoding="utf-8") and "রাব্বি" not in file.read_text(encoding="utf-8"), file.name


def test_forget_me_needs_the_same_person_to_be_sure(home):
    pet, fake, clock, said = home
    pet.voices.names["Voice 1"] = "Rabby"
    pet.heard("Bumble Q, forget me")
    pet.voices.label = "Voice 2"
    pet.heard("yes")  # somebody else
    assert len(pet.brain.memory.facts()) == 4
    pet.voices.label = "Voice 1"
    pet.heard("no")
    assert "I am keeping you" in said()
    pet.heard("yes")
    assert len(pet.brain.memory.facts()) == 4


def test_forget_me_from_an_unknown_voice_forgets_nobody(home):
    pet, fake, clock, said = home
    pet.faces, pet.people = Room(["Rabby"], 1), 2
    pet.heard("Bumble Q, forget me")
    pet.heard("yes")
    assert "I am not sure who you are" in said() and len(pet.brain.memory.facts()) == 4


def test_forget_that_drops_what_it_just_learned(home):
    pet, fake, clock, said = home
    pet.brain._post = lambda body: ['{"remember": ["The key is under the mat."]}'] if "response_format" in body else ["Okay!"]
    pet.heard("Bumble Q, the key is under the mat")
    assert len(pet.brain.memory.facts()) == 5
    pet.heard("Forget that")
    assert "The key is under the mat." not in [f["fact"] for f in pet.brain.memory.facts()] and "it is gone" in said()


@pytest.mark.parametrize("words, me", [("forget me", True), ("Forget everything about me", True), ("আমাকে ভুলে যাও", True), ("don't forget the milk", False),
                                       ("forget Mitu's face", False)])
def test_understands_forget_me(words, me):
    assert bool(main.FORGET_ME.search(words)) is me


def test_the_dashboard_shows_edits_and_forgets_people(home):
    from pet.panel import Panel
    pet, fake, clock, said = home
    pet.see = lambda: {"objects": [], "people": []}
    p = Panel(pet, "cam", Door())
    state = p.state()
    assert {"talk", "memories", "faces", "here", "limits", "settings"} <= set(state) and {"fact", "since"} <= set(state["memories"][0])
    rabby = next(x for x in state["known"] if x["name"] == "Rabby")
    assert rabby["facts"] == ["Rabby likes tea.", "রাব্বি works in Dhaka."] and rabby["voice"]
    assert "0.0" not in json.dumps(state["known"])  # never the prints themselves
    p.do("correct", {"text": "Rabby likes tea.", "to": "Rabby likes coffee."})
    assert "Rabby likes coffee." in [f["fact"] for f in pet.brain.memory.facts()]
    p.do("owner", {"text": "Mitu"})
    assert pet.known.owner() == "Mitu"
    p.do("forget-person", {"text": "Rabby"})
    assert [x["name"] for x in p.state()["known"]] == ["Mitu"]
    for what, given in (("forget-person", {"text": "Bob"}), ("owner", {"text": "Bob"}), ("correct", {"text": "x", "to": "y"}), ("correct", {"text": "The cat is Mini."})):
        with pytest.raises(Refused):
            p.do(what, given)
