"""Talking by turns: quick to hear, quick to answer, quick to stop, and never over somebody."""
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from pet import family, brain, ears, idle, main, turns
from tests.test_pet_mood import body, spoken  # noqa: F401

BLOCK = 1024


def sound(level, blocks=1):
    return np.random.default_rng(1).standard_normal(BLOCK * blocks).astype(np.float32) * level


def until(true, seconds=3.0):
    end = time.monotonic() + seconds
    while not true() and time.monotonic() < end:
        time.sleep(0.01)
    return true()


def test_a_phrase_is_handed_on_at_its_first_pause_and_again_after_more_words():
    p, early = ears.Phrases(), []
    for level in [0.1] * 10 + [0.0] * 3 + [0.1] * 10 + [0.0] * 8:
        if p.feed(sound(level)) is not None:
            early.append("end")
        elif (so_far := p.paused()) is not None:
            early.append(len(so_far) // BLOCK)
    assert early[0] < early[1] and early[2] == "end" and len(early) == 3


@pytest.mark.parametrize("level, expected", [(0.1, True), (0.012, True), (0.002, False)])
def test_soft_voices_count_as_talking_and_silence_does_not(level, expected):
    t = ears.Talking()
    for n in range(8):
        t.feed(sound(level), 100 + n * 0.064)
    assert t.now(100.5) is expected


def test_a_gap_between_syllables_is_still_talking_but_a_fan_is_not_for_ever():
    t = ears.Talking()
    for n in range(10):
        t.feed(sound(0.0 if n in (5, 6) else 0.05), 100 + n * 0.064)
    assert t.now(100.6)
    for n in range(300):
        t.feed(sound(0.05), 101 + n * 0.064)
    assert not t.now(101 + 300 * 0.064)


def listener(text="hello there", seconds=0.0):
    t = ears.Transcriber.__new__(ears.Transcriber)
    t.runs = 0

    def write(audio):
        t.runs += 1
        time.sleep(seconds)
        return text, -0.1
    t._text = write
    return t


def test_words_looked_at_early_are_not_written_down_twice():
    t, phrase = listener(), sound(0.1, 20)
    t.ahead(phrase[:-BLOCK * 4])
    assert t.text(phrase) == "hello there" and t.runs == 1
    assert t.sure[1] == pytest.approx(len(phrase) / ears.RATE)


def test_another_phrase_or_more_words_are_looked_at_afresh():
    t, phrase = listener(), sound(0.1, 40)
    t.ahead(phrase[:BLOCK * 10])
    t.text(phrase)  # they went on for much longer
    t.text(sound(0.2, 12))
    assert t.runs == 3


def test_the_slow_step_runs_once_for_the_same_sound():
    runs = []
    model = SimpleNamespace(encode=lambda f: runs.append(1) or len(runs))
    ears.encode_once(model)
    a = np.ones((4, 30), np.float32)
    nearly = a.copy()
    nearly[:, 12] = 0
    assert model.encode(a) == model.encode(nearly) == 1
    assert model.encode(a * 2) == 2


def test_the_voice_is_fetched_before_the_speaker_asks_and_without_the_silence_in_front():
    asked = threading.Event()

    def pieces():
        asked.set()
        yield np.zeros(800, np.int16)
        yield np.concatenate((np.zeros(1600, np.int16), np.full(800, 5000, np.int16)))
        yield np.zeros(400, np.int16)  # silence later on belongs to the voice
    made = turns.ahead(pieces())
    assert asked.wait(1)
    out = list(made)
    assert len(out[0]) % turns.PACKET == 0 and turns.LEAD + 800 <= len(out[0]) < turns.LEAD + 800 + turns.PACKET
    assert (out[0][-800:] == 5000).all() and len(out[1]) == 400  # the voice itself is untouched


def test_a_voice_that_fails_still_says_so():
    def pieces():
        raise OSError
        yield
    with pytest.raises(OSError):
        list(turns.ahead(pieces()))


def test_it_waits_for_someone_still_talking_and_says_nothing_if_they_break_in(monkeypatch):
    left = [True] * 3
    turns.give_way(lambda: bool(left and left.pop()), threading.Event())
    assert not left
    stop, begun = threading.Event(), time.monotonic()
    turns.give_way(lambda: stop.set() or True, stop)
    assert time.monotonic() - begun < 1 and list(turns.sentences("ab", None, stop, threading.Event())) == []
    monkeypatch.setattr(turns, "GIVE_WAY", 0.1)
    turns.give_way(lambda: True, threading.Event())  # a noisy room
    assert list(turns.sentences("ab", None, threading.Event(), threading.Event())) == ["a", "b"]


def test_the_speaker_is_not_opened_when_they_went_on(body, monkeypatch):  # noqa: F811
    pet, fake, _ = body
    monkeypatch.setattr(turns, "give_way", lambda talking, stop: stop.set())
    pet.say("Hello!")
    assert not any(d[0] == "play" for d in fake.did) and pet._saying is None
    assert pet.last_said == "" and not pet.talk  # and its page does not say that it said it


def test_someone_is_noticed_before_they_have_finished(monkeypatch):
    monkeypatch.setattr(turns, "LISTEN_EVERY", 0.01)
    looked, size = [], [0]

    def hear():
        size[0] += 2000
        return np.zeros(size[0], np.float32)
    turns.watch(hear, lambda: False, lambda clip: looked.append(len(clip)) or len(looked) == 2, 16000)
    assert until(lambda: len(looked) == 2)
    time.sleep(0.1)
    assert len(looked) == 2 and looked[0] >= 12800 and looked[1] - looked[0] >= 8000


def talking(pet, said="I love the big green trees outside"):
    pet._saying, pet.last_said = threading.Event(), said
    return pet._saying


@pytest.mark.parametrize("words, sure, stops", [
    ("I want to ask something", 0.8, False),  # it finishes its sentence first
    ("So you", 0.58, False),
    ("Bumble Q", 0.2, True),  # its name always works
    ("stop", 0.3, True),
    ("some noise from the room", 0.3, False),
    ("love the big green trees", 0.9, False),  # its own voice
    ("green trees", 0.9, False),  # and a scrap of it
])
def test_only_real_words_from_somebody_stop_it(body, words, sure, stops):  # noqa: F811
    pet, fake, _ = body
    stop = talking(pet)
    fake.glimpse = lambda clip: (words, sure)
    fake.learn = lambda *_, **__: ([], 0, {})
    assert pet._broken_in(np.zeros(16000)) is stops and stop.is_set() is stops
    pet.transcriber, stop = SimpleNamespace(text=lambda p: words, sure=(sure, 1.0)), talking(pet)
    pet.heard(words)
    assert stop.is_set() is stops


@pytest.mark.parametrize("call", ["Bumble Q", "Q!"])
def test_when_called_it_says_salam_and_turns_to_them(body, call):  # noqa: F811
    pet, fake, _ = body
    fake.seen = {"objects": [], "people": [[0.7, 0.2, 0.95, 0.9]]}
    pet.heard(call)
    assert "Assalamu alaikum!" in " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    went = [d for d in fake.did if d[0] == "turn"]
    assert went[0][1] > 0 and [d[2] for d in went[1:]] == [-main.commands.SPEED, main.commands.SPEED]  # to them, then a nod


def words_for(pet, fake, name):
    pet.faces = SimpleNamespace(works=True, who=lambda: [(name, name)], unasked=lambda: False)
    pet.look_around()
    return " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))


def test_someone_special_has_a_hello_of_her_own(body, monkeypatch):  # noqa: F811
    pet, fake, clock = body
    monkeypatch.setattr(family, "NOW", family.Family(hellos={"ayesha": "Hello, Ayesha! Come hug me!"}))
    pet.awake_until = clock[0] + 40  # in the middle of a talk
    said = words_for(pet, fake, "Ayesha")
    assert "Come hug me" in said
    fake.did.clear()
    assert "hug" not in words_for(pet, fake, "Ayesha")  # not again a moment later


def test_others_do_not(body):  # noqa: F811
    pet, fake, _ = body
    said = words_for(pet, fake, "Mitu")
    assert "Mitu" in said and "hug" not in said and "pretty" not in said


def test_its_heart_is_in_its_personality():
    for part in ("Your religion is Islam", "your first word is \"Alhamdulillah!\"", "Feel first"):
        assert part in brain.PERSONA


def test_the_people_special_to_it_come_from_a_private_file(tmp_path):
    example = family.load(family.FILE.with_name("pet-family.example.json"))
    assert "Ayesha" in example.about and "waiting for you" in example.hello("AISHA") and example.hello("Mitu") is None
    assert family.load(tmp_path / "none.json") == family.Family()
    for broken in ("{", "[]", '{"hellos": [{"say": "Hi"}]}'):
        (tmp_path / "broken.json").write_text(broken, encoding="utf-8")
        assert family.load(tmp_path / "broken.json") == family.Family()


def test_the_same_way_twice_is_one_movement():
    assert idle.flowing([(-1, 0, 0.5), (-1, 0, 0.5), (1, 0, 0.5)]) == [(-1, 0, 1.0), (1, 0, 0.5)]


def asleep_alone(pet, clock):
    clock[0] += main.ALONE_SECONDS + 1
    pet.look_around()
    return pet.mood.name == main.SLEEPY


def test_it_sleeps_when_nobody_is_around_and_keeps_quiet(body):  # noqa: F811
    pet, fake, clock = body
    clock[0] += main.ALONE_SECONDS - 5
    pet.look_around()
    assert pet.mood.name != main.SLEEPY
    assert asleep_alone(pet, clock)
    fake.did.clear()
    fake.is_moving = True  # a curtain
    for _ in range(40):  # long enough to miss Rabby, if it were awake
        clock[0] += 60
        pet.noise_at = clock[0]
        pet.look_around()
    assert pet.mood.name == main.SLEEPY and not spoken(fake)


def test_somebody_wakes_it(body):  # noqa: F811
    pet, fake, clock = body
    assert asleep_alone(pet, clock)
    fake.seen = {"objects": [], "people": [[0.4, 0.2, 0.6, 0.9]]}
    for _ in range(2):
        clock[0] += 1
        pet.look_around()
    assert pet.mood.name != main.SLEEPY


def questions(fake):
    said = " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    return sum(q in said for q in main.WHAT_SOUND + main.WHAT_MOVES)


@pytest.mark.parametrize("what", ["sound", "movement"])
def test_it_asks_about_a_sound_or_a_movement_but_not_again_and_again(body, what):  # noqa: F811
    pet, fake, clock = body
    fake.seen = {"objects": [], "people": [[0.4, 0.2, 0.6, 0.9]]}
    for _ in range(2):  # they arrive, and are greeted
        pet.look_around()
    clock[0] += 60
    pet.awake_until = 0
    fake.did.clear()
    if what == "sound":
        pet.transcriber = SimpleNamespace(text=lambda p: "")
        pet.heard(sound(0.1, 10))
    else:
        fake.is_moving = True
    pet.look_around()
    assert questions(fake) == 1
    fake.did.clear()
    pet.awake_until, pet.noise_at = 0, clock[0]
    clock[0] += 2
    pet.look_around()
    assert questions(fake) == 0


def test_a_soft_rustle_or_someone_talking_raises_no_question(body):  # noqa: F811
    pet, fake, clock = body
    pet.transcriber = SimpleNamespace(text=lambda p: "")
    pet.heard(sound(0.01, 10))
    assert pet.noise_at == float("-inf")
    pet.noise_at, fake.talking = clock[0], True
    assert not pet._wonders(clock[0], True)


@pytest.mark.parametrize("written, said", [
    (["*I huff and ", "turn away.*  No ", "thank you!"], ["No thank you!"]),
    (["I am *re", "ally* happy."], ["I am really happy."]),
    (["*giggles* Hello!"], ["Hello!"]),
    (["Two * three is six."], ["Two three is six."]),
    (["Plain words. And more."], ["Plain words.", "And more."]),
])
def test_stage_directions_are_not_read_aloud(written, said):
    assert [" ".join(s.split()) for s in brain._sentences(iter(written))] == said


def test_its_own_echo_does_not_make_it_wait(body):  # noqa: F811
    pet, fake, clock = body
    fake.talking, pet.quiet_since = True, clock[0]
    assert not pet._someone_talking()
    clock[0] += pet.echo_seconds + 0.01
    assert pet._someone_talking()


def test_it_ends_after_its_sentence_and_never_in_the_middle(monkeypatch):
    monkeypatch.setattr(turns, "IN_TIME", 0.05)
    dot, stop, enough = object(), threading.Event(), threading.Event()
    part = np.ones(800, np.int16)  # a tenth of a second
    said = []
    for piece in turns.sentences([part, part, part, dot, part, part, dot, part, dot], dot, stop, enough):
        said.append(piece)
        if len(said) == 1:
            enough.set()  # somebody has said something that it will answer
    assert len(said) == 3


def test_all_of_it_is_said_when_nobody_wants_anything(monkeypatch):
    monkeypatch.setattr(turns, "IN_TIME", 0.02)
    dot, begun = object(), time.monotonic()
    said = list(turns.sentences([np.ones(800, np.int16), dot] * 3, dot, threading.Event(), threading.Event()))
    assert len(said) == 3 and 0.2 <= time.monotonic() - begun < 1.5  # in time, and not all at once


def test_only_whole_sentences_have_a_full_stop(monkeypatch):
    from pet import voice
    monkeypatch.setattr(voice, "speak", lambda text, rate=0, pitch=0: [np.ones(160, np.int16)])
    assert [p is voice.FULL_STOP for p in voice.pieces(["Then you must never die,", "because I am here!"], stops=True)] == [False, False, True]
    assert len(list(voice.pieces(["One.", "Two."]))) == 2


def busy(pet, said="Look at the big green trees. They are so tall."):
    stop, enough = main._Event(), main._Event()
    pet._saying, pet.last_said, pet._voices[stop] = stop, said, enough
    return stop, enough


def test_an_answer_lets_the_sentence_before_it_end(body):  # noqa: F811
    pet, fake, _ = body
    stop, enough = busy(pet)
    pet.heard("tell me about the moon please")
    assert enough.is_set() and not stop.is_set()
    assert ("Hi!", 0, 0) in spoken(fake) or any("Hi!" in str(p) for p in spoken(fake))


def test_talk_that_is_not_meant_for_it_changes_nothing(body):  # noqa: F811
    pet, fake, _ = body
    stop, enough = busy(pet)
    fake.answer = ""
    pet.heard("did you lock the door upstairs")
    assert not stop.is_set() and not enough.is_set()


def test_its_own_name_in_its_own_mouth_does_not_stop_it(body):  # noqa: F811
    pet, fake, _ = body
    stop, enough = busy(pet, "My name is Bumble Q and I love you.")
    for own in ("Bumble Q", "My name is Bumble Q"):
        pet.heard(own)
    assert not stop.is_set() and not enough.is_set() and not spoken(fake)


def test_it_starts_nothing_by_itself_while_it_talks(body):  # noqa: F811
    pet, fake, clock = body
    fake.seen = {"objects": [], "people": [[0.4, 0.2, 0.6, 0.9]]}
    busy(pet)
    pet.news.put("Dinner is ready!")
    fake.is_moving = True
    for _ in range(100):
        clock[0] += 1
        pet.noise_at = clock[0]
        pet.look_around()
    assert not spoken(fake) and not pet.news.empty()
