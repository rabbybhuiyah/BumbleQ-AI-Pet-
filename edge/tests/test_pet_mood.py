import json
import random
import urllib.error
import urllib.request
from types import SimpleNamespace

import numpy as np
import pytest

from pet import ears, idle, main, phone, settings, sight, sounds, status, voice
from pet.camera import SPEAKER_RATE, Head
from pet.ears import TAP
from pet.mood import ALERT, ALERT_SECONDS, CURIOUS, HAPPY, HURT, SLEEPY, STYLES, Mood


def test_mood_follows_the_transition_rules():
    m = Mood(0, sleepy_after=300, happy_for=90)
    m.update(299)
    assert m.name == CURIOUS
    m.update(300)
    assert m.name == SLEEPY  # nothing happened for a long time
    m.noticed(400)
    assert m.name == ALERT  # movement wakes it
    m.update(400 + ALERT_SECONDS)
    assert m.name == CURIOUS
    m.enjoyed(500)
    m.noticed(510, new=True)
    assert m.name == HAPPY  # an arrival does not end happiness
    m.update(590)
    assert m.name == CURIOUS
    m.update(811)
    assert m.name == SLEEPY


def test_only_its_name_or_touch_ends_a_rest():
    m = Mood(0)
    m.rest(1)
    m.noticed(2, new=True)
    m.update(3)
    assert m.name == SLEEPY and m.resting
    m.enjoyed(4)
    assert m.name == HAPPY and not m.resting


def test_idle_movements_end_where_they_began_and_go_both_ways():
    every = idle.EVERY
    for turns in every:
        assert sum(p * s for p, _, s in turns) == pytest.approx(0)
        assert sum(t * s for _, t, s in turns) == pytest.approx(0)
        assert [(-p, -t, s) for p, t, s in turns] in every


def test_idle_waits_longer_when_sleepy_and_keeps_people_in_view():
    i = idle.Idle(0, random.Random(1))
    assert not i.due(STYLES[CURIOUS].idle[0] - 1, CURIOUS) and i.due(STYLES[CURIOUS].idle[1], CURIOUS)
    assert not i.due(STYLES[CURIOUS].idle[1], SLEEPY)
    i.busy(100)
    assert not i.due(101, ALERT)
    assert all(i.pick(HAPPY, watching=True) in idle.TILTS for _ in range(30))
    assert any(i.pick(HAPPY, watching=False) in idle.GLANCES for _ in range(30))


def test_sounds_are_short_clean_and_different():
    made = {name: sounds.sound(name) for name in sounds.SOUNDS}
    for pcm in made.values():
        assert pcm.dtype == np.int16 and 0.2 < len(pcm) / 8000 < 1.1 and pcm[0] == pcm[-1] == 0
        assert abs(pcm).max() > 5000
    assert len({pcm.tobytes() for pcm in made.values()}) == len(made)


def test_says_where_the_nearest_person_is():
    assert sight.where([]) == ""
    assert sight.where([[0.0, 0.1, 0.3, 1.0], [0.8, 0.4, 0.9, 0.5]]) == "to your left, close by"
    assert sight.where([[0.8, 0.4, 0.9, 0.7]]) == "to your right, further away"


def test_notices_new_things_once():
    n = sight.Novelty()
    assert n.new(["cat"], 0) == []  # one look may be wrong
    assert n.new(["cat", "cat"], 1) == ["cat"]
    assert n.new(["cat"], 2) == []
    assert n.new([], 700) == n.new(["cat"], 701) == []
    assert n.new(["cat"], 702) == ["cat"]


def test_settings_reload_and_survive_mistakes(tmp_path):
    file = tmp_path / "pet.json"
    live = settings.Live(file)
    assert live.now == settings.Settings()
    file.write_text('{"idle_motion": false, "sleepy_after": 60}')
    assert live.refresh().sleepy_after == 60 and not live.now.idle_motion
    for bad in ('{"sleepy_after": "soon", "idle_motion": 1, "tap_shift": 0, "happy_for": NaN, "x": 1}', "[]", "{oops"):
        assert settings.parse(bad) == settings.Settings()
    file.unlink()
    assert live.refresh() == settings.Settings()


def test_status_is_only_for_this_computer():
    server = status.serve(lambda: {"mood": "happy"}, 0)
    url = f"http://127.0.0.1:{server.server_address[1]}"

    def get(path="/state.json", **headers):
        with urllib.request.urlopen(urllib.request.Request(url + path, headers=headers), timeout=5) as r:
            return json.loads(r.read()), r.headers["Access-Control-Allow-Origin"]

    try:
        assert get() == ({"mood": "happy"}, None)
        assert get(Origin="http://localhost:3000")[1] == "http://localhost:3000"
        assert get(Origin="http://evil.example")[1] is None
        for path, headers in (("/state.json", {"Host": "evil.example"}), ("/", {}),
                              ("/state.json", {"Sec-Fetch-Site": "cross-site"})):
            with pytest.raises(urllib.error.HTTPError):
                get(path, **headers)
    finally:
        server.shutdown()


def test_head_is_not_still_until_the_picture_is(monkeypatch):
    monkeypatch.setattr(Head, "_call", lambda *_: "")
    monkeypatch.setattr("pet.camera.STILL_SECONDS", 0.2)
    head = Head("rtsp://a:b@10.0.0.5/x")
    assert head.still()
    head.turn(0.5, seconds=0)
    assert not head.still()


class Fake:
    """Stands in for every part of the body, and writes down what happens to it."""

    def __init__(self):
        self.did, self.seen, self.words = [], {"objects": [], "people": []}, ""
        self.kept = []
        self.strength, self.is_moving, self.is_still = 0.5, False, True
        self.talking, self.wish = False, {}
        self.has_picture, self.answer, self.panned = True, "Hi!", 0.0

    def turn(self, *turn): self.did.append(("turn", *turn))
    def glide(self, pan, tilt=0.0, seconds=0.3, over=1.2): self.did.append(("turn", pan, tilt, seconds))
    def end(self): return 0
    def wiggle(self): self.did.append("wiggle")
    def still(self, ago=0): return self.is_still
    def play(self, pieces, stop=None, ended=lambda: None):
        self.did.append(("play", list(pieces)))
        ended()
    def deafen(self): pass
    def listen(self, after=0): pass
    def voice_now(self): return self.talking
    def follow(self, seconds): self.did.append(("follow", seconds))
    def halt(self): self.did.append("halt")
    def following(self): return False
    def felt(self, enough, ago=0): return self.strength >= enough, 0.0, self.strength
    def sees(self): return self.has_picture
    def picture(self): return "before"
    def turned(self, before): return True
    def moving(self): return self.is_moving
    def text(self, phrase): return phrase
    def remember(self, heard, answer="", voice="", present=()): self.kept.append((voice, heard, answer))
    def tidy(self): return 0, 0
    def learn(self, text, voice=""): self.did.append(("learn", text)); return [], 0, self.wish

    def talk_ended(self): return False
    def forget_lately(self): return []

    def remark(self, sees, mood, where, language, who="", present=()):
        self.did.append(("remark", language))
        return iter(["Knock knock!"])

    def talk(self, heard, sees, mood="", where="", language="", named=True, eyes_work=True, who="", voice="",
             present=(), alone=False):
        self.did.append(("reply", heard, mood, where))
        self.asked = {"language": language, "named": named, "eyes_work": eyes_work, "who": who, "voice": voice,
                      "present": list(present), "alone": alone}
        return iter([self.answer] if self.answer else [])


@pytest.fixture
def body(monkeypatch, tmp_path):
    clock = [1000.0]
    monkeypatch.setattr(main, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(idle, "time", SimpleNamespace(sleep=lambda s: None))
    monkeypatch.setattr(voice, "speak", lambda text, rate=0, pitch=0: [(text, rate, pitch)])
    at_once = lambda target, daemon: SimpleNamespace(start=target)
    monkeypatch.setattr(main, "threading", SimpleNamespace(Thread=at_once))
    fake = Fake()
    pet = main.Pet(head=fake, speaker=fake, brain=fake, ears=fake, transcriber=fake, follower=fake,
                   shake=fake, see=lambda: fake.seen, live=settings.Live(tmp_path / "pet.json"))
    return pet, fake, clock


def spoken(fake):
    return [p for d in fake.did if d[0] == "play" for p in d[1]]


def test_a_touch_makes_a_sound_a_movement_and_a_happy_pet(body):
    pet, fake, _ = body
    pet.touched()
    words = " ".join(p[0] for p in spoken(fake) if isinstance(p, tuple))
    assert any(ouch in words for ouch in main.OUCH)  # an instant ouch, no phone, no ring
    assert "wiggle" in fake.did and pet.mood.name == HAPPY
    assert pet.state()["light"] == STYLES[HAPPY].light


@pytest.mark.parametrize("change", [{"strength": 0.1}, {"is_still": False}, {"has_picture": False}])
def test_a_clap_or_its_own_motor_is_not_a_touch(body, change):
    pet, fake, _ = body
    vars(fake).update(change)
    pet.touched()
    assert fake.did == [] and pet.mood.name == CURIOUS


def test_falls_asleep_then_wakes_when_talked_to(body):
    pet, fake, clock = body
    clock[0] += 361
    pet.look_around()
    assert pet.mood.name == SLEEPY
    assert [d for d in fake.did if d[0] == "turn"][0][1:3] in ((0.0, -0.25), (0.0, 0.25))  # nods off slowly
    fake.seen = {"objects": ["person"], "people": [[0.0, 0.1, 0.3, 1.0]]}
    pet.heard("Bumble Q, how are you?")
    assert ("reply", "Bumble Q, how are you?", STYLES[SLEEPY].feeling, "to your left, close by") in fake.did
    assert pet.mood.name == HAPPY


def test_an_arrival_makes_it_alert_and_it_says_hello(body):
    pet, fake, clock = body
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    pet.look_around()
    clock[0] += 1
    pet.look_around()
    assert pet.mood.name == ALERT and ("follow", 15) in fake.did
    assert spoken(fake)[1][0] == "Buzz buzz, Bumble Q is here!"  # the first sentence of INTRO


def test_told_to_be_quiet_it_stays_quiet_and_still(body):
    pet, fake, clock = body
    pet.heard("Bumble Q, go to sleep")
    fake.did.clear()
    fake.seen, fake.is_moving = {"objects": ["person"], "people": [[0.0, 0.2, 0.2, 1.0]]}, True
    for _ in range(500):
        clock[0] += 1
        pet.look_around()
    pet.touched()
    assert fake.did == [] and pet.mood.name == SLEEPY


def test_idle_movement_looks_at_people_and_can_be_turned_off(body, tmp_path):
    pet, fake, clock = body
    (tmp_path / "pet.json").write_text('{"chatty": false}')
    fake.seen = {"objects": ["person"], "people": [[0.0, 0.2, 0.2, 1.0]]}
    pet.look_around()
    pet.presence.arrived = lambda *_: False
    clock[0] += 200
    pet.look_around()
    assert fake.did == [("follow", 4)]
    (tmp_path / "pet.json").write_text('{"idle_motion": false, "chatty": false}')
    fake.did.clear()
    for _ in range(300):
        clock[0] += 1
        pet.look_around()
    assert fake.did == []


def test_an_asked_turn_still_moves_the_head(body):
    pet, fake, _ = body
    pet.heard("Bumble Q, turn left")
    turns = [d for d in fake.did if d[0] == "turn"]
    assert len(turns) == 1 and turns[0][1] < 0 and spoken(fake)[0][0].startswith("Okay, I turned my head to the left")


def test_stays_out_of_talk_that_is_not_for_it(body):
    pet, fake, clock = body
    pet.heard("Bumble Q, hello")
    assert fake.asked["named"] and fake.asked["language"] == "English"
    until, fake.answer = pet.awake_until, None
    fake.did.clear()
    clock[0] = until + 1  # the conversation window has closed
    fake.asked = None
    pet.heard("So that turns on the firewall")
    # No wake word is needed: its brain is asked, passed as an aside (not named), and it keeps quiet.
    assert fake.asked is not None and not fake.asked["named"]
    assert not spoken(fake) and pet.awake_until == until  # ignored, and not kept awake
    pet.heard("Bumble Q, turn right")
    assert any(d[0] == "turn" for d in fake.did)  # a command still works when it is called


def test_talk_without_its_name_still_reaches_its_brain(body):
    pet, fake, clock = body
    clock[0] += 500  # long after anything was said
    pet.heard("আমি আজ অনেক খুশি")
    assert fake.asked is not None and not fake.asked["named"] and fake.asked["language"] == "English"
    assert spoken(fake)  # said as it was, with nobody calling its name: its brain answered anyway


def test_calling_its_name_alone_makes_it_notice_at_once(body):
    pet, fake, clock = body
    clock[0] += 500
    pet.heard("Bumble Q!")
    assert not hasattr(fake, "asked")  # no thinking: answered from lines it keeps ready
    assert spoken(fake) and pet.awake_until > clock[0]


def test_a_follow_up_in_the_conversation_window_needs_no_name(body):
    pet, fake, clock = body
    pet.heard("Bumble Q, hello")
    clock[0] += 10
    pet.heard("আর তুমি কী করছ?")
    assert fake.asked["named"]  # answered as part of the conversation, not as stray chatter
    pet.heard("turn right")
    assert any(d[0] == "turn" for d in fake.did)  # and a command works without its name while talking


def test_says_when_it_cannot_see(body):
    pet, fake, clock = body
    fake.has_picture = False
    pet.heard("Bumble Q, look at me")
    assert not any(d[0] == "turn" for d in fake.did) and "eyes are not working" in spoken(fake)[0][0]
    pet.heard("Bumble Q, what do you see?")
    assert fake.asked["eyes_work"] is False and pet.state()["eyes"] is False


def test_looks_for_someone_out_of_view(body, monkeypatch):
    from pet import commands
    monkeypatch.setattr(commands, "SETTLE_SECONDS", 0)
    pet, fake, _ = body
    looks = iter([[], []] + [[]] + [[[0.4, 0.25, 0.6, 0.95]]])
    pet.see = lambda: {"objects": [], "people": next(looks)}
    pet.heard("Bumble Q, look at me")
    assert len([d for d in fake.did if d[0] == "turn"]) == 2  # stops as soon as it finds them
    assert fake.did[-1] == ("follow", main.AWAKE_SECONDS)  # and keeps them in the middle
    assert [p[0] for p in spoken(fake)][0] == "Let me find you!" and "looking straight at you" in spoken(fake)[-1][0]


def test_brain_passes_only_when_nobody_named_it(tmp_path):
    from pet.brain import Brain, Memory
    b = Brain("k", lambda body: ["PA", "SS."], Memory(tmp_path / "m.json"))
    assert list(b.talk("log back in", [], named=False)) == [] and b._history == []
    assert list(b.talk("Bumble Q, say pass", [])) == ["PASS."]


def quiet_minutes(pet, clock, minutes):
    for _ in range(int(minutes * 60)):
        clock[0] += 1
        pet.look_around()


def pet_said(fake):
    return sum(any(isinstance(p, tuple) and p[0].endswith("?") and any(p[0] in q for q in main.WHAT_MOVES) for p in d[1])
               for d in fake.did if d[0] == "play")


def test_only_chats_when_something_is_new_or_moving(body):
    pet, fake, clock = body
    remarks = lambda: [d for d in fake.did if d[0] == "remark"]
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    quiet_minutes(pet, clock, 20)
    assert not remarks()  # someone is there, but nothing new or moving: it stays quiet
    fake.is_moving = True
    fake.did.clear()
    quiet_minutes(pet, clock, 20)
    asked = [p[0] for p in spoken(fake) if isinstance(p, tuple) and p[0].endswith("?") and any(p[0] in q for q in main.WHAT_MOVES)]
    assert asked  # now that something moves, it asks about it
    assert len(remarks()) + pet_said(fake) <= main.UNANSWERED  # and gives up when nobody answers


def test_it_looks_and_cries_for_its_owner_when_he_is_gone(body):
    pet, fake, clock = body
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}  # somebody else is there; alone it would sleep
    for _ in range(2):
        pet.look_around()
    for _ in range(int(main.MISS_SECONDS // 60) + 1):  # they stay, but he does not come
        pet.awake_until = 0
        clock[0] += 60
        pet.look_around()
    pet.awake_until = 0
    assert any(p[0] in " ".join(main.MISSING) for p in spoken(fake) if isinstance(p, tuple))
    for _ in range(int(main.CRY_SECONDS // 60) + 1):
        pet.awake_until = 0
        clock[0] += 60
        pet.look_around()
    assert any(p[0] in " ".join(main.MISSING_CRY) for p in spoken(fake) if isinstance(p, tuple))


def test_it_will_not_answer_explicit_or_rude_words(body):
    pet, fake, _ = body
    for rude in ("do you like sex?", "let us make love", "tell me about porno", "are you naked"):
        fake.did.clear()
        fake.phrases = lambda: iter([rude])
        pet.run()
        assert any("tiny baby" in p[0] for p in spoken(fake) if isinstance(p, tuple))


def test_does_not_start_a_chat_over_a_conversation_or_when_told_not_to(body, tmp_path):
    pet, fake, clock = body
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    fake.answer = None
    for _ in range(60):
        pet.heard("and then we log in to the server")
        quiet_minutes(pet, clock, 1 / 6)
    assert not [d for d in fake.did if d[0] == "remark"]
    (tmp_path / "pet.json").write_text('{"chatty": false}')
    quiet_minutes(pet, clock, 10)
    assert not [d for d in fake.did if d[0] == "remark"]


def test_a_remark_is_not_remembered_as_something_a_person_said(tmp_path):
    from pet.brain import Brain, Memory
    b = Brain("k", lambda body: ["Knock ", "knock!"], Memory(tmp_path / "m.json"))
    assert list(b.remark([], "happy", "", "English")) == ["Knock knock!"]
    assert [m["content"] for m in b._history] == ["(silence)", "Knock knock!"]


def test_waits_for_someone_who_goes_on_talking(body):
    pet, fake, clock = body
    fake.talking = True
    pet.heard("Bumble Q, I was thinking")
    assert not spoken(fake)
    pet.heard("that we could play a game")
    assert [d[1] for d in fake.did if d[0] == "reply"][-1] == "Bumble Q, I was thinking that we could play a game"
    assert spoken(fake)  # it waits only once, or a noisy room would silence it


def test_answers_what_it_held_back_when_nothing_more_comes(body):
    pet, fake, clock = body
    fake.talking = True
    pet.heard("Bumble Q, how are you?")
    fake.talking = False
    clock[0] += 3
    pet.look_around()
    assert spoken(fake)[-1][0] == "Hi!" and not pet.unfinished


def test_taps_reach_the_pet(body):
    pet, fake, _ = body
    fake.phrases = lambda: iter([None, TAP, "Bumble Q, hello"])
    pet.run()
    assert pet.taps == 1 and any(d[0] == "reply" for d in fake.did)


def test_learns_from_what_it_is_told_but_not_from_side_talk_or_turns(body):
    pet, fake, clock = body
    pet.heard("Bumble Q, my friend is called Doctor")
    pet.heard("Bumble Q, turn left")
    fake.answer = None
    pet.heard("and then we log in to the server")
    assert [d[1] for d in fake.did if d[0] == "learn"] == ["Bumble Q, my friend is called Doctor"]


def test_a_greeting_opens_a_conversation_window(body):
    pet, fake, clock = body
    fake.seen = {"objects": ["person"], "people": [[0.4, 0.25, 0.6, 0.95]]}
    pet.look_around()
    clock[0] += 1
    pet.look_around()
    assert spoken(fake)  # it greeted
    assert pet.awake_until > clock[0]  # and answers the reply without needing its name again


def test_always_answers_in_english_even_when_spoken_to_in_bangla(body):
    pet, fake, clock = body
    pet.heard("Bumble Q, how are you?")
    assert fake.asked["language"] == "English"
    pet.heard("বাম্বল কিউ, তুমি কেমন আছো?")
    assert fake.asked["language"] == "English"  # understood Bangla, still answers in English
    assert voice.language("Hello") == "en" and voice.language("তুমি কেমন আছো?") == "bn"  # speech is still read as Bangla


def voices(*labels):
    """Hears these voices, one for each phrase."""
    left = iter(labels)
    return SimpleNamespace(named=lambda label: "Voice" not in label.split(",")[0], who=lambda phrase, text: next(left))


def test_the_brain_hears_whose_voice_it_is(body):
    pet, fake, _ = body
    pet.voices = voices("Voice 1", "Voice 2, Claude", "Voice 1")
    pet.heard("Bumble Q, my word is rabbit")
    assert fake.asked["voice"] == "Voice 1"
    pet.heard("turtle")
    assert fake.asked["voice"] == "Voice 2, Claude"
    pet.heard("turn left")
    assert fake.kept[-1][:2] == ("Voice 1", "turn left")


@pytest.mark.parametrize("second, words, voice, kept", [
    ("Voice 2, Claude", "my word is turtle", "Voice 2, Claude", [("Voice 1", "Bumble Q, my word is rabbit", "")]),
    ("Voice 1", "Bumble Q, my word is rabbit my word is turtle", "Voice 1", []),
    ("Unclear voice", "Bumble Q, my word is rabbit my word is turtle", "Voice 1", []),
])
def test_does_not_join_the_words_of_two_people(body, second, words, voice, kept):
    pet, fake, _ = body
    pet.voices = voices("Voice 1", second)
    fake.talking = True
    pet.heard("Bumble Q, my word is rabbit")
    pet.heard("my word is turtle")
    assert [d[1] for d in fake.did if d[0] == "reply"][-1] == words
    assert fake.asked["voice"] == voice and fake.kept == kept


def test_keeps_a_turn_its_brain_could_not_answer(body):
    pet, fake, _ = body
    pet.voices = voices("Voice 2, Claude")

    def talk(*_, **__):
        raise urllib.error.URLError("down")

    fake.talk = talk
    pet.heard("Bumble Q, my word is turtle")
    assert fake.kept == [("Voice 2, Claude", "Bumble Q, my word is turtle", main.SORRY["en"])]


def talk(level, seconds=1.0):
    return (np.random.default_rng(3).standard_normal(int(16000 * seconds)) * level).astype(np.float32)


def test_a_loud_scolding_makes_it_cry_until_someone_is_kind(body):
    pet, fake, clock = body
    for _ in range(4):
        pet.loudness.shouted(talk(0.05))
    pet.loudness.shouted = lambda phrase: True
    pet.heard("Bumble Q, you are a bad robot!")
    cry, (words, *_), *_ = spoken(fake)
    assert np.array_equal(cry, sounds.sound("cry")) and words in " ".join(main.CRY)
    assert pet.mood.name == HURT and "wiggle" in fake.did
    pet.loudness.shouted = lambda phrase: False
    pet.heard("what is two plus two?")  # just talking does not cheer it up
    assert pet.mood.name == HURT
    fake.did.clear()
    pet.heard("I am sorry, do not cry")
    assert pet.mood.name == HAPPY and spoken(fake)[1][0] in " ".join(main.COMFORTED)


def test_scolding_words_said_calmly_or_shouting_something_else_do_not_make_it_cry(body):
    pet, fake, _ = body
    pet.loudness.shouted = lambda phrase: False
    pet.heard("Bumble Q, that was a stupid film")
    pet.loudness.shouted = lambda phrase: True
    pet.heard("Bumble Q, come here!")
    assert pet.mood.name == HAPPY


def test_shouting_at_someone_else_does_not_make_it_cry(body):
    pet, _, _ = body
    pet.loudness.shouted = lambda phrase: True
    pet.heard("that is a stupid idea")  # neither called nor in a talk
    assert pet.mood.name != HURT


def test_shut_up_makes_it_cry_and_is_still_obeyed(body):
    pet, _, _ = body
    pet.loudness.shouted = lambda phrase: True
    pet.heard("Bumble Q, shut up!")
    assert pet.mood.resting and pet.awake_until == 0.0


def test_tears_dry_by_themselves():
    mood = Mood(0.0)
    mood.scolded(1.0)
    mood.noticed(50.0, new=True)
    mood.update(80.0)
    assert mood.name == HURT
    mood.update(92.0)
    assert mood.name == CURIOUS


def test_a_shout_is_told_from_talking_by_what_is_usual_here():
    ears_ = ears.Loudness()
    assert not any(ears_.shouted(talk(0.05)) for _ in range(5))
    assert ears_.shouted(talk(0.12)) and not ears_.shouted(talk(0.06))
    quiet = ears.Loudness()
    assert not any(quiet.shouted(talk(level)) for level in (0.01, 0.01, 0.01, 0.03))  # louder, but still quiet


@pytest.mark.parametrize("words, scold, kind", [
    ("You are so annoying!", True, False), ("stop crying", True, True), ("তুমি খুব খারাপ!", True, False), ("একদম চুপ!", True, False),
    ("good boy", False, True), ("সরি, কেঁদো না", False, True), ("no, thank you", False, False), ("what a bad day", False, False),
    ("I know, no problem", False, False)])
def test_scolding_and_kind_words(words, scold, kind):
    assert ears.scolding(words) is scold and ears.comforting(words) is kind


def test_the_crying_fits_the_speaker():
    cry = sounds.sound("cry")
    assert cry.dtype == np.int16 and 2.5 < len(cry) / SPEAKER_RATE < 4.5 and 8000 < np.abs(cry).max() < 32000


def test_every_mood_can_move_about():
    for name in STYLES:
        idle.Idle(0.0).pick(name, True)
