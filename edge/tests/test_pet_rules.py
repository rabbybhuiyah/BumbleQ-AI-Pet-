"""The rules of its memory: what is let in, what is the same, what contradicts, what waits for a human, and what goes."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from pet import migrate, rules
from pet.brain import Brain
from pet.events import Events
from pet.memory import Memory, Talks
from pet.panel import _review, _shown
from pet.rules import DHAKA, Heard, Likeness, Rules
from test_pet_mood import body, spoken  # noqa: F401

PEOPLE = [("Rabby", "রাব্বি"), ("Mitu", "মিতু")]
SURE = {"confidence": 0.9}
NOW = datetime(2027, 1, 10, 12, 0, tzinfo=DHAKA)


@pytest.fixture
def clock(monkeypatch):
    at = [NOW]
    real = rules.moment
    monkeypatch.setattr(rules, "moment", lambda when=None: at[0] if when is None else real(when))
    return at


def memory(tmp_path, *facts, **more):
    m = Memory(tmp_path / "m.json", lambda: PEOPLE, **more)
    if facts:
        m.change(list(facts))
    return m


def thinking(m, *answers):
    asked, left = [], list(answers)
    return Brain("k", lambda body: (asked.append(body), [json.dumps(left.pop(0))])[1], m), asked


def tells(**fact):
    return {"remember": [fact]}


def words(m):
    return [f["fact"] for f in m.facts()]


def one(m, fact):
    return next(f for f in m.everything() if f["fact"] == fact)


# --- gates ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, seconds", [("", 2), ("...", 2), ("।", 2), ("uh", 2), ("Hmm, uh.", 2), ("হুম", 2), ("mango", 2), ("[Voice 1] কোনা", 2), ("the thing", 0.6)])
def test_noise_is_dropped_before_it_costs_anything(tmp_path, text, seconds):
    b, asked = thinking(memory(tmp_path))
    assert b.learn(text, "Rabby", 0.9, seconds) == ([], 0, {}) and not asked and b.memory.everything() == []


@pytest.mark.parametrize("text, seconds", [("yes", 0.4), ("হ্যাঁ", 0.4), ("Mitu", 0.5), ("রাব্বি", 2), ("sick", 1), ("stop that", 0.5), ("I got a new job", 2)])
def test_short_words_that_matter_get_through(text, seconds):
    assert not rules.too_little(text, seconds, ["Rabby", "রাব্বি", "Mitu"])


@pytest.mark.parametrize("text, is_mixed", [("আমি office যাব আজকে", True), ("ami kalke bari jabo", True), ("I like tea", False), ("আমি চা খাই", False), ("Mitu আজকে আসবে", False)])
def test_tells_mixed_lines(text, is_mixed):
    assert rules.mixed(text, ["Mitu", "মিতু"]) is is_mixed


@pytest.mark.parametrize("text, voice, confidence, reason", [
    ("ami office e kaj korbo", "Rabby", 0.45, "mixed"), ("I work at the bank now", "Rabby", 0.2, "badly"), ("I work at the bank now", "Unclear voice", 0.9, "unclear")])
def test_doubtful_lines_wait_for_review_and_never_reach_deepseek(tmp_path, text, voice, confidence, reason):
    m = memory(tmp_path)
    b, _ = thinking(m, tells(fact="Rabby works at the bank.", who="Rabby"))
    assert b.learn(text, voice, confidence)[0] == []
    fact, = m.everything()
    assert fact["status"] == "quarantined" and reason in fact["review_reason"] and fact["expires_at"] and m.facts() == []
    assert "bank" not in b._fitting("Do you remember the bank? Rabby works at the bank", ["Rabby"], "Rabby", True)[0]


def test_a_mixed_line_that_was_heard_well_is_fine(tmp_path):
    b, _ = thinking(memory(tmp_path), tells(fact="Rabby works at the bank.", who="Rabby"))
    assert b.learn("ami bank e kaj kori", "Rabby", 0.8)[0] == ["Rabby works at the bank."]


def test_a_doubtful_line_changes_and_deletes_nothing(tmp_path):
    m = memory(tmp_path, "Rabby lives in Dhaka.")
    b, _ = thinking(m, {"remember": [{"fact": "Rabby lives in Khulna."}], "forget": [1], "again": [1]}, {"forget": [1]})
    b.learn("no, ami Khulna te thaki ekhon", "Rabby", 0.4)
    b.learn("something about living there", "Rabby", 0.1)
    assert words(m) == ["Rabby lives in Dhaka."] and m.facts()[0]["hit_count"] == 1


def test_said_once_is_for_this_session_and_said_twice_or_confirmed_is_for_good(tmp_path, clock):
    m = memory(tmp_path)
    tea, jazz, chess = ({"fact": f"Rabby likes {x}.", "who": "Rabby", "kind": "like"} for x in ("tea", "jazz", "chess"))
    b, asked = thinking(m, {"remember": [tea]}, {"remember": [jazz]}, {"remember": [chess]}, {"remember": [jazz]})
    b.learn("I like tea", "Rabby", 0.9)
    b.learn("I like jazz", "Rabby", 0.9)
    b.learn("Remember that I like chess", "Rabby", 0.9)
    assert [f["tier"] for f in m.facts()] == ["session", "session", "long_term"] and one(m, "Rabby likes chess.")["verified"]
    assert "Rabby likes tea. (since 2027-01-10, heard once)" in b._fitting("tea", ["Rabby"], "Rabby", True)[0]
    b.learn("I like jazz, really", "Rabby", 0.9)
    assert one(m, "Rabby likes jazz.")["tier"] == "long_term" and one(m, "Rabby likes jazz.")["hit_count"] == 2
    clock[0] += timedelta(hours=25)
    assert words(m) == ["Rabby likes jazz.", "Rabby likes chess."]  # past its time it is not used, even before it is removed
    assert m.tidy() == (1, 0) and len(m.everything()) == 2


def test_the_language_model_can_say_that_something_was_repeated(tmp_path):
    m = memory(tmp_path)
    b, asked = thinking(m, tells(fact="Rabby likes tea.", who="Rabby"), {"again": [1, 99, "x"]})
    b.learn("I like tea", "Rabby", 0.9)
    b.learn("tea is my favourite, as I said", "Rabby", 0.9)
    assert m.facts()[0]["tier"] == "long_term" and "heard once" in asked[1]["messages"][1]["content"]


@pytest.mark.parametrize("fact", ["Bumble Q sees a chair.", "A bottle is in view.", "Bumble Q turned left.", "Q sees a chair.", "Rabby told Bumble to nod.", "Rabby asked Bumble Q to look up.", "Bumble Q is now sleepy.", 'Rabby said "কোনা".'])
def test_sights_moves_and_stray_words_are_not_memories(tmp_path, fact):
    b, _ = thinking(memory(tmp_path), tells(fact=fact))
    assert b.learn("some words that were said", "Rabby", 0.9)[0] == [] and b.memory.everything() == []


def test_a_quotation_inside_a_real_fact_is_kept():
    assert rules.fact_gate("The person who said 'This is your Granny' is Bumble Q's granny.")[0] == "keep"
    assert rules.fact_gate('The owner said "উল্টা পড়ছে".')[0] == "quarantine" == rules.fact_gate('The owner asked "where is it?".')[0]


def test_what_it_sees_and_does_goes_to_its_own_tables(tmp_path):
    hidden = [False]
    e = Events(tmp_path / "e.sqlite", lambda: hidden[0])
    assert e.saw(["chair", "person"], 2, ["Rabby"], 100.0)
    assert not e.saw(["chair", "person"], 2, ["Rabby"], 200.0)  # the same view
    assert not e.saw(["cup"], 0, [], 110.0) and e.saw(["cup"], 0, [], 300.0)  # too soon, then later
    hidden[0] = True
    assert not e.saw(["bed", "person"], 1, ["Mitu"], 500.0)  # privacy mode
    e.did("move", asked="left", result="moved")
    rows = e.rows("observations")
    assert [(r[2], r[3], json.loads(r[4])) for r in rows] == [("rabby", 2, ["chair", "person"]), ("unknown", 2, ["chair", "person"]), (None, 0, ["cup"])]
    assert all(r[1].endswith("+06:00") for r in rows) and e.rows("telemetry")[0][2] == "move"
    e.forget_person("Rabby")
    assert [r[2] for r in e.rows("observations")] == ["unknown", None]
    with sqlite3.connect(tmp_path / "e.sqlite") as db:
        db.execute("UPDATE observations SET at = '2020-01-01T00:00:00+06:00'")
    db.close()
    e.tidy()
    assert e.rows("observations") == [] and len(e.rows("telemetry")) == 1


def test_the_pet_writes_down_sights_and_moves(body, tmp_path):  # noqa: F811
    pet, fake, clock_ = body
    pet.events = Events(tmp_path / "e.sqlite")
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    pet.look_around()
    pet.heard("Bumble Q, turn left")
    assert pet.events.rows("observations")[0][2] == "unknown" and [r[2] for r in pet.events.rows("telemetry")].count("move") == 1


def test_how_sure_it_was_goes_along_and_the_worse_half_counts(body):  # noqa: F811
    pet, fake, _ = body
    got = []
    pet.brain.learn = lambda text, voice="", **how: (got.append(how), ([], 0, {}))[1]
    fake.sure = (0.8, 2.0)
    pet.transcriber = type("T", (), {"text": lambda self, p: p, "sure": (0.8, 2.0)})()
    pet.heard("Bumble Q, my friend is called Doctor")
    pet.unfinished, pet.unfinished_voice, pet.sure = "Bumble Q, my friend", "", (0.3, 1.0)
    pet.heard("is called Doctor")
    for _ in range(100):
        if len(got) == 2:
            break
        __import__("time").sleep(0.01)
    assert got == [{"confidence": 0.8, "seconds": 2.0}, {"confidence": 0.3, "seconds": 3.0}]


# --- one way to write everything ----------------------------------------------------------------------------------------

def test_all_names_of_a_person_are_one_id(tmp_path):
    m = Memory(tmp_path / "m.json", lambda: PEOPLE, lambda: "Rabby", lambda: {"Voice 1": "Rabby"})
    for fact in ({"fact": "Rabby likes tea.", "who": "Rabby"}, {"fact": "Rabi Bhaiya likes tea.", "who": "Rabi Bhaiya"}, {"fact": "রাব্বি likes tea.", "who": "রাব্বি"},
                 {"fact": "Voice 1 likes tea.", "who": "Voice 1"}, {"fact": "The owner likes tea."}):
        m.change([fact], heard=Heard(lasting=True, source_id=fact["fact"], **SURE))
    fact, = m.everything()
    assert fact["who"] == "Rabby" and fact["hit_count"] == 5 and len(fact["source_ids"]) == 5 and fact["canonical_key"].startswith("rabby.")


def test_a_voice_number_nobody_knows_waits_for_review(tmp_path):
    m = memory(tmp_path)
    assert m.change([{"fact": "Voice 3 has a cat.", "who": "Voice 3"}], heard=Heard(text="I have a cat", **SURE)) == []
    assert m.everything()[0]["status"] == "quarantined"


def test_labels_and_spaces_do_not_change_the_hash_but_the_raw_words_stay(tmp_path):
    plain = rules.canonical("Rabby likes tea")
    for text in ("[Rabby]  Rabby   likes tea.", "Talk to me: Rabby likes tea", "Voice 1: Rabby likes the tea!", "What I see > [Unclear voice] Rabby likes tea"):
        assert rules.canonical(text) == plain
    assert rules.content_hash("rabby", plain) != rules.content_hash("mitu", plain)
    m = memory(tmp_path)
    b, _ = thinking(m, tells(fact="Rabby likes tea.", who="Rabby"))
    b.learn("I  like   tea!", "Rabby", 0.9)
    assert m.facts()[0]["audit_payload"][0]["raw"] == "[Rabby] I  like   tea!"
    assert "audit_payload" not in _shown(m.facts()[0])


def test_secrets_and_health_are_not_kept_in_the_raw_words_either(tmp_path):
    m = memory(tmp_path)
    b, _ = thinking(m, tells(fact="Rabby has a bank account.", who="Rabby"),
                    {"remember": [{"fact": "Mitu is ill.", "health": True}, {"fact": "Mitu likes soup.", "who": "Mitu"}]})
    b.learn("my bank PIN is 4455 by the way", "Rabby", 0.9)
    b.learn("I am very ill and I like soup", "Mitu", 0.9)
    text = (tmp_path / "m.json").read_text(encoding="utf-8")
    assert "4455" not in text and "ill" not in text and "soup" in text


def test_midnight_in_dhaka_is_one_moment_however_it_is_written(tmp_path, clock):
    late = datetime(2026, 12, 31, 18, 0, 30, tzinfo=timezone.utc)  # half a minute into the new year in Dhaka
    assert rules.iso(late) == "2027-01-01T00:00:30+06:00" == rules.iso("2027-01-01T00:00:30") == rules.iso(late.timestamp())
    assert rules.day(late) == "2027-01-01" and rules.day(late - timedelta(minutes=1)) == "2026-12-31"
    m = memory(tmp_path)
    clock[0] = rules.moment(late - timedelta(minutes=1))
    m.change([{"fact": "Rabby wished a happy new year.", "who": "Rabby"}], heard=Heard(source_id="a", lasting=True))
    clock[0] = rules.moment(late)
    m.change([{"fact": "Rabby wished a happy new year!", "who": "Rabby"}], heard=Heard(source_id="b", lasting=True))
    fact, = m.everything()
    assert (fact["since"], fact["created_at"], fact["last_seen_at"]) == ("2026-12-31", "2026-12-31T23:59:30+06:00", "2027-01-01T00:00:30+06:00")
    assert fact["hit_count"] == 2


# --- the same again -----------------------------------------------------------------------------------------------------

def test_the_same_again_is_counted_and_not_written_twice(tmp_path, clock):
    m = memory(tmp_path, {"fact": "Mitu has a red bike.", "who": "Mitu"})
    clock[0] += timedelta(days=2)
    assert m.change([{"fact": "Mitu has the red bike", "who": "Mitu"}], heard=Heard(text="my red bike", source_id="t2", **SURE)) == []
    fact, = m.everything()
    assert fact["hit_count"] == 2 and fact["last_seen_at"] == "2027-01-12T12:00:00+06:00" and fact["source_ids"] == ["t2"] and fact["confidence_score"] == 0.9
    m.change([{"fact": "Mitu has a red bike.", "who": "Mitu"}], heard=Heard(source_id="t2"))
    assert m.everything()[0]["hit_count"] == 2  # one turn counts once


def meaning(**vectors):
    """Stands in for a sentence model: texts that hold the same key word mean the same."""
    def embed(texts):
        return np.array([next((v for k, v in vectors.items() if k in t), [0, 0, 1]) for t in texts], np.float32)
    return Likeness(embed)


def test_the_same_in_other_words_is_merged_into_the_older_or_verified_one(tmp_path, clock):
    alike = meaning(bike=[1, 0.1, 0], bicycle=[1, 0, 0], scooter=[1, 0.8, 0])
    m = memory(tmp_path, likeness=alike)
    say = lambda fact, source, **more: m.change([{"who": "Mitu", **fact}], heard=Heard(source_id=source, lasting=True, **SURE, **more))
    assert say({"fact": "Mitu got a new bike."}, "a") and not say({"fact": "Mitu bought a bicycle."}, "b")
    assert say({"fact": "Mitu rides a scooter."}, "c")  # 0.78: not alike enough
    assert say({"fact": "Mitu keeps the bicycle there.", "kind": "place"}, "d")  # another category
    assert m.change([{"fact": "Rabby bought a bicycle.", "who": "Rabby"}], heard=Heard(source_id="e", lasting=True))  # another person
    assert say({"fact": "Mitu never rides a bicycle."}, "f")  # the opposite, however alike
    fact = one(m, "Mitu got a new bike.")
    assert fact["source_ids"] == ["a", "b"] and fact["hit_count"] == 2
    clock[0] += timedelta(days=31)
    assert say({"fact": "Mitu has one more bicycle."}, "g")  # outside the window


def test_a_verified_record_is_preferred_over_an_older_one(tmp_path):
    m = memory(tmp_path, likeness=meaning(boat=[1, 0, 0]), rules=Rules(same_from=0.9))
    base = {"who": "Mitu", "since": "2027-01-01", "status": "active", "created_at": rules.iso(), "last_seen_at": rules.iso()}
    (tmp_path / "m.json").write_text(json.dumps([{**base, "id": "old", "fact": "Mitu owns a boat."}, {**base, "id": "sure", "fact": "Mitu has her boat.", "verified": True}]), encoding="utf-8")
    m.change([{"fact": "Mitu sails some boat.", "who": "Mitu"}])
    assert [f.get("hit_count", 1) for f in m.everything()] == [1, 2]


def test_without_a_model_only_the_same_words_are_merged(tmp_path):
    m = memory(tmp_path)
    assert not m._alike.meaning
    assert m.change(["Mitu painted the garden walls yellow last week."]) and not m.change(["Mitu painted garden wall yellow last week."])
    assert m.change(["Mitu painted the garden walls purple last week.", "Box 7 holds the long red winter scarves.", "Box 8 holds the long red winter scarves."]) != []
    assert len(m.facts()) == 4


# --- contradictions -------------------------------------------------------------------------------------------------------

def test_a_surer_verified_correction_supersedes(tmp_path):
    m = memory(tmp_path, {"fact": "Rabby lives in Dhaka.", "who": "Rabby"})
    b, _ = thinking(m, tells(fact="Rabby lives in Khulna.", who="Rabby"))
    b.learn("Please remember, I live in Khulna now", "Rabby", 0.9)
    old, new = m.everything()
    assert old["status"] == "superseded" and old["superseded_by_id"] == new["id"] and words(m) == ["Rabby lives in Khulna."]
    told = b._fitting("where do I live? Dhaka or Khulna, do you remember", ["Rabby"], "Rabby", True)[0]
    assert "Khulna" in told and "Dhaka" not in told


@pytest.mark.parametrize("said, sure", [("I live in Khulna", 0.9), ("Remember that I live in Khulna", 0.4)])
def test_otherwise_both_stay_and_a_human_decides(tmp_path, clock, said, sure):
    m = memory(tmp_path, {"fact": "Rabby lives in Dhaka.", "who": "Rabby"})
    b, _ = thinking(m, tells(fact="Rabby lives in Khulna.", who="Rabby"))
    b.learn(said, "Rabby", sure)
    old, new = m.everything()
    assert old["conflicts_with"] == [new["id"]] and new["conflicts_with"] == [old["id"]] and len(m.facts()) == 2
    assert "another memory says otherwise" in b._fitting("live", ["Rabby"], "Rabby", True)[0]
    clock[0] += timedelta(days=40)
    assert m.tidy() == (0, 0)  # an open question does not expire
    shown = _review(m.everything())
    assert len(shown["conflicts"]) == 1 and {f["fact"] for f in shown["conflicts"][0]} == {"Rabby lives in Dhaka.", "Rabby lives in Khulna."}
    assert b.decide(new["id"], "keep") and words(m) == ["Rabby lives in Khulna."] and _review(m.everything())["conflicts"] == []
    assert b.decide(old["id"], "restore") and words(m) == ["Rabby lives in Dhaka."]  # undone: they change places
    assert one(m, "Rabby lives in Khulna.")["superseded_by_id"] == old["id"]


@pytest.mark.parametrize("one_, other, conflict", [
    ("Rabby likes tea.", "Rabby dislikes tea.", True), ("Rabby likes tea.", "Rabby likes coffee.", False), ("Rabby is happy.", "Rabby is sad today.", True),
    ("Rabby's favourite food is biryani.", "Rabby's favorite food is pizza.", True), ("Rabby's wife is called Trina.", "Rabby's wife is coming.", False),
    ("Rabby lives in Dhaka.", "Rabby lives in Dhaka, Bangladesh.", False), ("Rabby lives in Dhaka.", "Mitu lives in Khulna.", False),
    ("Rabby's friend is called Doctor.", "Rabby's friend is called Kai.", False), ("Mitu's birthday is 12 May.", "Mitu's birthday is May 12.", False)])
def test_knows_what_contradicts(tmp_path, one_, other, conflict):
    m = memory(tmp_path, one_, other)
    assert all(bool(f.get("conflicts_with")) is conflict for f in m.everything())


def test_both_can_be_right_and_a_pinned_one_is_never_replaced(tmp_path):
    m = memory(tmp_path, "Rabby works at the bank.", "Rabby works at the school.")
    a, b = m.everything()
    assert m.review(a["id"], "both") and all(f["verified"] and "conflicts_with" not in f for f in m.facts())
    assert m.review(a["id"], "pin") and not m.review("nothing", "pin") and not m.review(a["id"], "restore")
    m.change(["Rabby works at the zoo."], heard=Heard(confidence=1.0, verified=True))
    assert one(m, "Rabby works at the bank.")["status"] == "active"


# --- keeping, expiring, summing up ----------------------------------------------------------------------------------------

def test_quarantine_expires_unless_pinned_or_kept(tmp_path, clock):
    m = memory(tmp_path)
    m.change(["Rabby has a goat.", "Rabby has a duck.", "Rabby has a horse."], heard=Heard(text="x", quarantine="heard badly", confidence=0.2))
    goat, duck, horse = m.everything()
    assert m.review(duck["id"], "pin") and m.review(horse["id"], "keep") and words(m) == ["Rabby has a horse."]
    clock[0] += timedelta(days=29)
    assert m.tidy() == (0, 0)
    clock[0] += timedelta(days=2)
    assert m.tidy() == (1, 0) and [f["fact"] for f in m.everything()] == ["Rabby has a duck.", "Rabby has a horse."]


def test_a_quarantined_fact_heard_clearly_later_is_taken_up(tmp_path):
    m = memory(tmp_path)
    m.change(["Rabby has a goat."], heard=Heard(text="x", source_id="a", quarantine="heard badly", confidence=0.2))
    m.change(["Rabby has a goat."], heard=Heard(text="I have a goat", source_id="b", confidence=0.9))
    fact, = m.facts()
    assert fact["hit_count"] == 2 and fact["confidence_score"] == 0.9 and "expires_at" not in fact and "review_reason" not in fact


def test_memories_fade_slower_when_repeated_and_never_when_pinned(tmp_path, clock):
    m = memory(tmp_path)
    old = {"last_seen_at": rules.iso(NOW - timedelta(days=90))}
    assert m._weight(old) == pytest.approx(0.5) and m._weight({**old, "hit_count": 4}) > 0.75 and m._weight({**old, "pinned": True}) == 1.0


def test_a_full_memory_never_drops_what_is_pinned_or_verified(tmp_path, monkeypatch):
    monkeypatch.setattr("pet.memory.MOST", 3)
    m = memory(tmp_path, "Cup one is blue.", "Cup two is green.")
    m.review(m.facts()[0]["id"], "pin")
    m.change(["Cup three is red.", "Cup four is pink.", "Cup five is grey."])
    assert "Cup one is blue." in words(m) and len(m.facts()) == 3


def test_many_near_doubles_become_one_summary_that_can_be_undone(tmp_path, clock):
    m = memory(tmp_path, rules=Rules(same_from=0.999))
    for n, more in enumerate(("", " today", " again", " once more", " as always")):
        clock[0] = NOW + timedelta(days=n)
        m.change([{"fact": f"Mitu told Bumble Q the long funny story about the elephant{more}.", "who": "Mitu"}], heard=Heard(source_id=str(n), lasting=True))
    m.change([{"fact": "Mitu went to the market.", "who": "Mitu"}])
    assert m.tidy() == (0, 0) and len(m.facts()) == 6  # too fresh
    clock[0] = NOW + timedelta(days=12)
    assert m.tidy() == (0, 1) and len(m.facts()) == 2
    summary = m.facts()[-1]
    merged = [f for f in m.everything() if f.get("status") == "merged"]
    assert summary["source_ids"] == [f["id"] for f in merged] and len(merged) == 5 and {f["merged_into_id"] for f in merged} == {summary["id"]}
    assert "5 times, 2027-01-10 to 2027-01-14" in summary["fact"] and summary["hit_count"] == 5
    told = [f["fact"] for _, f in m.select("remember the story about the elephant", ["Mitu"], "Mitu", True)[0]]
    assert summary["fact"] in told and not {f["fact"] for f in merged} & set(told)
    assert m.tidy() == (0, 0)  # once is enough
    m.change([{"fact": merged[0]["fact"], "who": "Mitu"}], heard=Heard(source_id="z"))
    assert one(m, summary["fact"])["hit_count"] == 6  # told again: it counts for the summary
    assert m.review(merged[0]["id"], "restore") and merged[0]["fact"] in words(m)


def test_four_are_not_enough_and_verified_ones_are_left_alone(tmp_path, clock):
    m = memory(tmp_path, rules=Rules(same_from=0.999))
    for n, more in enumerate(("", " today", " again", " once more", " as always")):
        m.change([f"Mitu told Bumble Q the long funny story about the elephant{more}."], heard=Heard(source_id=str(n), lasting=True, verified=n == 0))
    clock[0] += timedelta(days=12)
    assert m.tidy() == (0, 0)


def test_forgetting_someone_leaves_no_trace_in_the_raw_words_or_links(tmp_path):
    m = memory(tmp_path, "Mitu lives in Dhaka.")
    m.change(["The shop is closed on Friday."], heard=Heard(text="[Mitu] the shop is closed on Friday", source_id="a", lasting=True))
    m.forget_person("Mitu")
    assert words(m) == ["The shop is closed on Friday."] and "Mitu" not in (tmp_path / "m.json").read_text(encoding="utf-8")


def test_rules_can_be_tuned_and_bad_ones_keep_the_default(tmp_path):
    file = tmp_path / "r.json"
    assert rules.load(file) == Rules()
    file.write_text(json.dumps({"session_hours": 48, "same_from": 1.5, "compact_at": 1, "aliases": {"Mitu": ["Mitu Apu"]}, "nonsense": 1}), encoding="utf-8")
    r = rules.load(file)
    assert r.session_hours == 48 and r.same_from == 0.90 and r.compact_at == 5 and r.aliases == {"Mitu": ["Mitu Apu"]}


# --- moving over --------------------------------------------------------------------------------------------------------

def test_moving_over_backs_up_loses_nothing_and_can_run_twice(tmp_path, capsys):
    file = tmp_path / "pet-memory.json"
    old = [{"fact": f, "since": "2026-12-31"} for f in (
        "Rabby likes tea.", 'Voice 2 said "বাবা".', "Rabby likes the tea!", "Rabby's wife is called Trina.", "Rabby's wife is called Mitu.", "Voice 1 has a cat.")]
    file.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "pet-people.json").write_text(json.dumps([{"name": "Rabby", "bn": "রাব্বি"}]), encoding="utf-8")
    before = file.read_bytes()
    assert migrate.main(["--file", str(file)]) == 0 and file.read_bytes() == before and "Nothing was changed" in capsys.readouterr().out
    assert migrate.main(["--file", str(file), "--apply"]) == 0
    backup, = tmp_path.glob("pet-memory-backup-*")
    assert (backup / "pet-memory.json").read_bytes() == before and (backup / "pet-people.json").exists()
    after = json.loads(file.read_text(encoding="utf-8"))
    assert [f["fact"] for f in after] == [f["fact"] for f in old]
    assert [f["status"] for f in after] == ["active", "quarantined", "merged", "active", "active", "quarantined"]
    assert after[2]["merged_into_id"] == after[0]["id"] and after[3]["conflicts_with"] == [after[4]["id"]]
    assert after[0]["created_at"] == "2026-12-31T00:00:00+06:00" and all(0 <= f["confidence_score"] <= 1 and f["canonical_key"] for f in after)
    m = Memory(file, lambda: [("Rabby", "রাব্বি")])
    assert migrate.plan(m, after) == (after, [])


def test_old_memories_are_not_touched_until_they_are_moved(tmp_path, clock):
    file = tmp_path / "m.json"
    old = [{"fact": f"Mitu told Bumble Q the long funny story about the elephant{x}.", "since": "2026-01-01"} for x in ("", " today", " again", " once more", " as always")]
    file.write_text(json.dumps(old), encoding="utf-8")
    m = Memory(file, lambda: PEOPLE)
    assert m.tidy() == (0, 0) and m.everything() == old and len(m.facts()) == 5


def test_a_diary_entry_is_dated_in_dhaka(tmp_path, clock):
    clock[0] = rules.moment(datetime(2026, 12, 31, 18, 30, tzinfo=timezone.utc))
    t = Talks(tmp_path / "t.json")
    t.add("They talked.", [])
    assert t.all()[0]["day"] == "2027-01-01"
