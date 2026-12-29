import io
import wave

import numpy as np
import pytest

from pet import brain, config, follow, voice
from pet.camera import Head, mulaw
from pet.ears import RATE, Phrases, called


def test_mulaw_matches_g711_reference_values():
    pcm = np.array([0, -1, 32767, -32768, 1000, -1000], np.int16)
    assert list(mulaw(pcm)) == [0xFF, 0x7F, 0x80, 0x00, 0xCE, 0x4E]


def test_phrases_are_cut_at_silence():
    rng = np.random.default_rng(1)
    block = lambda level: (rng.standard_normal(1024) * level).astype(np.float32)
    phrases, found = Phrases(), []
    for level in [0.001] * 30 + [0.1] * 20 + [0.001] * 5 + [0.1] * 10 + [0.001] * 30 + [0.1] * 1 + [0.001] * 30:
        out = phrases.feed(block(level))
        if out is not None:
            found.append(len(out) / RATE)
    assert len(found) == 1  # the short pause does not split it, and a click is ignored
    assert 2.2 < found[0] < 4


@pytest.mark.parametrize("text, expected", [
    ("Bumblebee, how are you?", True), ("Bumble Q!", True), ("Bumble queue", True), ("hey bumble bee", True), ("বাম্বলবি তুমি কেমন আছো", True),
    ("BAMBOKHIK tumi", True), ("ভাম্বল কিউ, তুমি কেমন আছো?", True), ("বাম\ufffdল কিউ, আমার নাম কি?", True), ("ভাম\ufffdো খি, তুমি", True), ("বামো খে, তুমি", True), ("বাম দিকে যাও", False), ("আজকে আমার খুব ভালো লাগছে", False), ("pass me the salt", False), ("bamboo chair", False), ("", False),
])
def test_hears_its_name(text, expected):
    assert called(text) is expected


def test_brain_sends_sight_and_keeps_a_short_memory():
    sent = []
    post = lambda body: (sent.append(body), {"choices": [{"message": {"content": " Woof! "}}]})[1]
    b = brain.Brain("k", post)
    for i in range(20):
        assert b.reply(f"hello {i}", ["person", "chair"]) == "Woof!"
    messages = sent[-1]["messages"]
    assert messages[0]["role"] == "system" and "person, chair" in messages[-1]["content"]
    assert len(messages) == brain.MEMORY + 2
    assert sent[-1]["thinking"] == {"type": "disabled"}


def test_voice_language_and_decoding():
    assert (voice.language("Hello"), voice.language("তুমি কেমন আছো?")) == ("en", "bn")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes((np.sin(np.arange(24000) / 10) * 9000).astype(np.int16).tobytes())
    pcm = voice.decode(buffer.getvalue())
    assert pcm.dtype == np.int16 and abs(len(pcm) - 8000) < 50 and abs(pcm).max() > 5000


def test_config_round_trip_keeps_other_values(tmp_path):
    env = tmp_path / ".env"
    config.save({"A": "1"}, env)
    config.save({"DEEPSEEK_API_KEY": "x=y"}, env)
    assert config.load(env) == {"A": "1", "DEEPSEEK_API_KEY": "x=y"}


def test_head_always_stops(monkeypatch):
    calls = []

    def call(self, action, body):
        calls.append(action)
        if action == "ContinuousMove":
            raise OSError
    monkeypatch.setattr(Head, "_call", call)
    Head("rtsp://a:b@10.0.0.5/x").wiggle()
    assert calls == ["ContinuousMove", "Stop"]


def test_follows_the_nearest_persons_head():
    assert follow.step([]) is None
    assert follow.step([[0.4, 0.25, 0.6, 0.95]]) is None  # already centred
    pan, tilt, seconds = follow.step([[0.8, 0.2, 1.0, 1.0], [0.1, 0.4, 0.12, 0.5]])
    assert pan > 0 and tilt == 0 and 0 < seconds <= 0.8  # turns right, to the bigger person
    assert follow.step([[0.0, 0.2, 0.2, 1.0]])[0] < 0
    assert follow.step([[0.4, 0.0, 0.6, 1.0]])[1] > 0  # head cut off at the top: look up
    assert follow.step([[0.4, 0.7, 0.6, 1.0]])[1] < 0


def test_introduces_itself_only_on_arrival():
    p = follow.Presence(away_seconds=120)
    seen = [(0, 1), (1, 1), (2, 1), (3, 0), (30, 1), (31, 1), (200, 0), (201, 1), (202, 1), (203, 1)]
    assert [t for t, someone in seen if p.arrived(bool(someone), t)] == [1, 202]


def test_stops_when_told_and_ignores_its_own_echo():
    from pet.ears import echo, wants_quiet
    assert all(map(wants_quiet, ("Stop, Bumblebee.", "Bumble Q, go to sleep", "চুপ করো", "Bumble Q off completely", "তুমি বন্ধ হও")))
    assert not any(map(wants_quiet, ("What can you see?", "tell me a story about a bus that would not stop at all")))
    assert echo("I see the clock and you", "Hello! I see the clock, and you.")
    assert not echo("Yes", "Yes, that's me!") and not echo("can you tell me a poem", "I see the clock.")


def test_speaks_sentence_by_sentence(monkeypatch):
    from pet import voice
    monkeypatch.setattr(voice, "speak", lambda s: s)
    assert list(voice.pieces("Hi! I am here. আমি ভালো আছি। তুমি?")) == ["Hi!", "I am here.", "আমি ভালো আছি।", "তুমি?"]


def test_feels_a_tap_but_not_speech_or_noise():
    from pet.ears import Taps

    def taps(levels):
        t = Taps()
        return sum(t.feed(np.full(1024, level, np.float32)) for level in levels)

    quiet = [0.003] * 6
    assert taps(quiet + [0.5] + quiet) == 1
    assert taps(quiet + [0.5, 0.1] + quiet + [0.4] + quiet) == 2
    assert taps(quiet + [0.1] + quiet) == 0  # too soft
    assert taps(quiet + [0.3, 0.003, 0.003, 0.003, 0.003] * 4) == 4  # quick taps
    assert taps(quiet + [0.4] * 8 + quiet) == 0  # speech
    assert taps(quiet + [0.4, 0.003, 0.3, 0.003, 0.4] + [0.05] * 3) == 0  # several sounds in a row
    assert taps([0.05] * 6 + [0.5] + [0.05] * 6) == 0  # a noisy room


def test_a_tap_must_also_shake_the_picture():
    import time
    from pet import shake
    rng = np.random.default_rng(0)
    room = rng.uniform(0, 255, (shake.SIZE[1], shake.SIZE[0])).astype(np.float32)
    assert shake.changed(room, room) == 0
    assert shake.changed(room, room + 8) == 0  # sensor noise is not a shake
    assert shake.changed(room, np.roll(room, 3, axis=1)) >= shake.SHAKE  # the picture jolted

    s = shake.Shake("http://127.0.0.1:1", "cam-1", watch=False)
    assert not s.felt()
    s.saw(time.monotonic() - shake.WINDOW - 1)
    assert not s.felt()  # a shake from a while ago is forgotten
    s.saw(time.monotonic())
    assert s.felt()


def test_understands_turn_commands():
    from pet import commands
    c = commands.command
    assert c("Turn your head left") == "left"
    assert c("Bumble Q, look right please") == "right"
    assert c("look up at the sky") == "up"
    assert c("look down at the floor") == "down"
    assert c("turn around and look behind you") == "around"
    assert c("Turn your head") == "around"
    assert c("মাথা ঘোরাও") == "around"
    assert c("In to the left") == "left"  # speech recogniser drops "turn"
    assert c("what is to the left?") is None
    assert c("nod your head") == "nod"
    assert c("shake your head") == "shake"
    assert c("Look at me!") == "me"
    assert c("বাঁ দিকে তাকাও") == "left"
    assert c("ডানে তাকাও") == "right"
    assert c("উপরে তাকাও") == "up"
    assert c("নিচে তাকাও") == "down"
    assert c("আমার দিকে তাকাও") == "me"
    assert c("পেছনে তাকাও") == "around"
    assert c("What can you see?") is None
    assert c("Turn on the lights") is None
    assert c("I left my key on the table") is None
    assert c("তোমার নাম কি?") is None


def test_really_turns_the_head_when_asked():
    from pet import commands

    class Head:
        calls: list = []

        def turn(self, pan, tilt=0.0, seconds=0.3):
            self.calls.append((pan, tilt, seconds))

    head = Head()
    note, kind = commands.perform("left", head, [])
    assert kind == "left" and "left" in note
    assert head.calls and head.calls[0][0] < 0 and head.calls[0][2] > 0  # panned left for a while
    head.calls.clear()
    assert commands.perform("me", head, [])[1] == "unseen" and not head.calls
    assert commands.perform("me", head, [[0.8, 0.2, 1.0, 1.0]])[1] == "me"
    assert head.calls and head.calls[0][0] > 0  # turned right, towards the person on that side
    head.calls.clear()
    commands.perform("nod", head, [])
    assert len(head.calls) == 2 and sum(c[1] for c in head.calls) == 0  # down then back up
    # the sentence spoken after a move is fixed for every outcome, in both languages
    for k in ("left", "right", "up", "down", "around", "me", "centred", "unseen", "nod", "shake", "failed"):
        assert commands.spoken(k, "en") and commands.spoken(k, "bn")


def test_speaker_ends_with_silence_so_the_last_word_is_heard(monkeypatch):
    from pet import camera

    class Sock:
        sent = b""

        def sendall(self, data):
            self.sent += data[16:]  # without the interleaving and RTP headers

    monkeypatch.setattr(camera, "TAIL_SECONDS", 0.1)
    sock, word = Sock(), np.full(400, 8000, np.int16)
    camera.Speaker._send(sock, iter([word, word]), None)
    silence = mulaw(np.zeros(1, np.int16))
    assert sock.sent.count(mulaw(word[:1])) == 800
    assert sock.sent.endswith(silence * 800)


def test_a_players_new_word_is_not_taken_for_its_own_echo():
    from pet.ears import echo
    assert not echo("My word is turtle.", "Yay! My word is elephant, your turn!")
    assert not echo("The next word is turtle", "The next word is elephant")
    assert echo("My word is elephant", "Yay! My word is elephant. Your turn!")  # a sentence before the last
    assert echo("My word is elephants", "My word is elephant!")  # its own voice, slightly misheard


def _brain(answer="Okay!"):
    sent = []
    return brain.Brain("k", lambda body: (sent.append(body), {"choices": [{"message": {"content": answer}}]})[1]), sent


def test_brain_is_told_who_said_each_turn():
    b, sent = _brain()
    b.reply("My word is elephant", [], who="Voice 1")
    b.remember("look left", "Okay, I turned!", who="Voice 1")
    b.reply("turtle", [], who="Voice 2, Claude")
    b.reply("what was the last word?", [], who="Voice 1")
    heard = [m["content"] for m in sent[-1]["messages"] if m["role"] == "user"]
    assert heard[0] == "[Voice 1] My word is elephant"
    assert heard[1] == "[Voice 1] look left"
    assert heard[2] == "[Voice 2, Claude] turtle"
    assert heard[3].endswith("[Voice 1] what was the last word?")


def test_brain_does_not_say_the_speaker_labels_aloud():
    b, sent = _brain("[Voice 2, Claude] [note] Your turn, Claude!")
    assert b.reply("turtle", [], who="Voice 2, Claude") == "Your turn, Claude!"
    b.reply("next", [])
    assert sent[-1]["messages"][2]["content"] == "Your turn, Claude!"


def _voices(monkeypatch):
    """Voices whose "embedding" is chosen by each clip's loudness, so no model is needed."""
    from pet import speakers
    directions = {}

    def clip(direction, seconds=2.0):
        level = 0.1 + 0.01 * len(directions)
        directions[round(level, 3)] = np.array(direction, np.float32) / np.linalg.norm(direction)
        return np.full(int(seconds * RATE), level, np.float32)

    return speakers.Voices(lambda audio: directions[round(float(audio[0]), 3)]), clip


def test_tells_voices_apart_and_remembers_their_names(monkeypatch):
    voices, clip = _voices(monkeypatch)
    assert voices.who(clip([1, 0, 0]), "hello Bumble Q") == "Voice 1"
    assert voices.who(clip([0, 1, 0]), "My name is Claude.") == "Voice 2, Claude"
    assert voices.who(clip([1, 0.2, 0]), "elephant") == "Voice 1"
    assert voices.who(clip([0.2, 1, 0], 0.6), "turtle") == "Voice 2, Claude"  # one word is enough once known


def test_does_not_guess_an_unclear_voice(monkeypatch):
    from pet.speakers import UNSURE
    voices, clip = _voices(monkeypatch)
    assert voices.who(clip([1, 0, 0], 0.6), "hi") == UNSURE  # too short to learn a new voice from
    assert voices.who(clip([1, 0, 0]), "hello there") == "Voice 1"
    assert voices.who(clip([0, 1, 0]), "hello there") == "Voice 2"
    assert voices.who(clip([1, 1, 0]), "rabbit") == UNSURE  # as much like one as the other
    assert voices.who(clip([1, 1, 0]), "My name is Rabbit") == UNSURE
    assert voices.who(clip([0, 1, 0]), "tiger") == "Voice 2"  # nobody was renamed
    assert voices.who(np.zeros(RATE, np.float32), "") == UNSURE


@pytest.mark.parametrize("text, name", [
    ("Hi, my name is Claude.", "Claude"), ("I'm Claude!", "Claude"), ("I am Claude, nice to meet you", "Claude"),
    ("আমার নাম রাব্বি।", "রাব্বি"), ("আমার নাম কি?", None), ("আমার নাম জানো?", None), ("Is my name Rabbit?", None),
    ("My name is not Rabbit", None), ("I'm hungry", None), ("I am Claude's friend", None), ("rabbit", None),
    ("My word is rabbit", None), ("I'm Bumble Q", None), ("What is my name?", None), ("Do you think my name is Rabbit?", None),
])
def test_learns_a_name_only_from_an_introduction(text, name):
    from pet.speakers import introduced
    assert introduced(text) == name
