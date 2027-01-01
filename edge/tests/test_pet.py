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
    ("Bumblebee, how are you?", True), ("Bumble Q!", True), ("Bumble queue", True), ("hey bumble bee", True), ("bumble", True),
    ("Q", True), ("q", True), ("Q, listen", True), ("কিউ", True), ("বাম্বলবি তুমি কেমন আছো", True),
    ("BAMBOKHIK tumi", True), ("ভাম্বল কিউ, তুমি কেমন আছো?", True), ("বাম\ufffdল কিউ, আমার নাম কি?", True), ("ভাম\ufffdো খি, তুমি", True), ("বামো খে, তুমি", True), ("বাম দিকে যাও", False), ("আজকে আমার খুব ভালো লাগছে", False), ("pass me the salt", False), ("bamboo chair", False), ("", False),
])
def test_hears_its_name(text, expected):
    assert called(text) is expected


def test_brain_sends_sight_and_keeps_a_short_memory(tmp_path):
    sent = []
    post = lambda body: (sent.append(body), [" Wo", "of! "])[1]
    b = brain.Brain("k", post, brain.Memory(tmp_path / "m.json"))
    for i in range(30):
        assert list(b.talk(f"hello {i}", ["person", "chair"])) == ["Woof!"]
    messages = sent[-1]["messages"]
    assert messages[0]["role"] == "system" and "person, chair" in messages[-1]["content"]
    assert len(messages) == brain.RECENT + 2
    assert sent[-1]["thinking"] == {"type": "disabled"}


def test_voice_language_and_decoding():
    assert (voice.language("Hello"), voice.language("তুমি কেমন আছো?")) == ("en", "bn")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(24000)
        w.writeframes((np.sin(np.arange(24000) / 10) * 9000).astype(np.int16).tobytes())
    import av
    mp3 = io.BytesIO()
    with av.open(io.BytesIO(buffer.getvalue())) as wav, av.open(mp3, "w", format="mp3",
            options={"id3v2_version": "0", "write_xing": "0"}) as out:
        stream = out.add_stream("mp3", rate=24000)
        for frame in wav.decode(audio=0):
            out.mux(stream.encode(frame))
        out.mux(stream.encode(None))
    data = mp3.getvalue()
    parts = list(voice.decode(data[i:i + 700] for i in range(0, len(data), 700)))
    assert len(parts) >= 2  # playing can start before all of it has arrived
    pcm = np.concatenate(parts)
    assert pcm.dtype == np.int16 and abs(len(pcm) - 8000) < 800 and abs(pcm).max() > 5000
    # ElevenLabs mp3s start with an ID3v2 tag; decode skips it and gives the same audio
    tagged = b"ID3\x04\x00\x00\x00\x00\x00\x0a" + b"\x00" * 10 + data
    assert np.array_equal(np.concatenate(list(voice.decode([tagged]))), pcm)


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
    monkeypatch.setattr(voice, "speak", lambda s, *_: [s])
    assert list(voice.pieces("Hi! I am here. আমি ভালো আছি। তুমি?")) == ["Hi!", "I am here.", "আমি ভালো আছি।", "তুমি?"]
    assert list(voice.pieces(iter(["Hi!", "I am here."]))) == ["Hi!", "I am here."]

    def broken(*_):
        yield "one"
        raise OSError
    monkeypatch.setattr(voice, "speak", broken)
    assert list(voice.pieces("Hi!")) == ["one"]  # a sentence that dies after starting is dropped, not fatal

    def dead(*_):
        raise OSError
        yield ""
    monkeypatch.setattr(voice, "speak", dead)
    with pytest.raises(OSError):
        list(voice.pieces("Hi!"))  # nothing was said at all: the caller is told


def test_sentences_are_ready_before_the_whole_answer():
    came = []

    def words():
        for word in ("Hel", "lo! ", "I am ", "3.5 years", " old. আমি", " ভালো। ", "Bye"):
            came.append(word)
            yield word
    cut = brain._sentences(words())
    assert next(cut) == "Hello!" and len(came) == 2
    assert list(cut) == ["I am 3.5 years old.", "আমি ভালো।", "Bye"]


def test_the_first_words_go_out_before_a_long_first_sentence_is_finished():
    words = ["আমি ", "খুব ", "ভালো ", "আছি, ", "রাব্বি! ", "তুমি ", "কেমন ", "আছো?"]
    assert list(brain._sentences(iter(words), eager=True))[:2] == ["আমি খুব ভালো আছি,", "রাব্বি!"]
    assert list(brain._sentences(iter(words)))[0] == "আমি খুব ভালো আছি, রাব্বি!"  # without eager: whole sentence


def test_only_what_was_heard_while_it_spoke_is_dropped(monkeypatch):
    from pet import ears
    monkeypatch.setattr(ears.threading.Thread, "start", lambda self: None)
    e, clock = ears.Ears("x"), [100.0]
    monkeypatch.setattr(ears.time, "monotonic", lambda: clock[0])
    e._heard(np.full(1024, 0.1, np.float32))  # said while it was thinking
    clock[0] = 100.3
    assert e.voice_now()
    e.deafen()
    clock[0] = 101.0
    e._heard(np.full(1024, 0.2, np.float32))  # its own voice
    e.listen(after=0.5)
    clock[0] = 101.6
    e._heard(np.full(1024, 0.3, np.float32))
    e._heard(np.zeros(1024, np.float32))
    assert not e.voice_now()
    kept = [e._blocks.get_nowait() for _ in range(e._blocks.qsize())]
    assert [None if b is None else round(float(b[0]), 1) for b in kept] == [0.1, None, 0.3, 0.0]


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
    assert shake.changed(room, np.roll(room, 3, axis=1)) >= 0.22  # the picture jolted

    s = shake.Shake("http://127.0.0.1:1", "cam-1", watch=False)
    felt = lambda: s.felt(0.22, wait=0)[0]
    assert not felt()
    s.saw(time.monotonic() - shake.WINDOW - 1, 0.5)
    assert not felt()  # a shake from a while ago is forgotten
    s.saw(time.monotonic(), 0.1)
    assert s.felt(0.22, wait=0) == (False, 0.1, 0.0)  # too weak, and it says how weak
    s.saw(time.monotonic(), 0.06, 0.5)
    assert s.felt(0.4, wait=0)[0]  # a light tap: little changes, but all of it moved


def test_a_light_tap_moves_the_whole_picture_but_a_passer_by_does_not():
    import cv2
    from pet import shake
    w, h = shake.FINE
    rng = np.random.default_rng(0)
    room = cv2.GaussianBlur(rng.uniform(0, 255, (h, w)).astype(np.float32), (0, 0), 3) * 4
    noise = lambda: rng.normal(0, 2, (h, w)).astype(np.float32)
    nudge = cv2.warpAffine(room, np.float32([[1, 0, 0.6], [0, 1, 0.3]]), (w, h), borderMode=cv2.BORDER_REPLICATE)
    passer_by = room.copy()
    passer_by[60:240, 100:180] = room[60:240, 110:190]
    assert shake.moved(room + noise(), nudge + noise()) > 0.3
    assert shake.moved(room + noise(), room + noise()) < 0.15
    assert shake.moved(room + noise(), passer_by + noise()) < 0.3


def test_a_tap_counts_when_the_picture_arrives_late():
    import threading
    import time
    from pet import shake
    s = shake.Shake("http://127.0.0.1:1", "cam-1", watch=False)
    threading.Timer(0.2, lambda: s.saw(time.monotonic(), 0.5)).start()
    assert s.felt(0.22, wait=2.0) == (True, 0.5, 0.0)


def test_someone_moving_does_not_count_as_a_tap():
    """A person moving can nudge the shift estimate, but the change does not line up with that shift."""
    from pet import shake
    s = shake.Shake("http://127.0.0.1:1", "cam-1", watch=False)
    s.saw(__import__("time").monotonic(), 0.074, 1.19, 0.072)  # logged from a real knock-free moment
    assert not s.felt(0.22, wait=0)[0]
    s.saw(__import__("time").monotonic(), 0.06, 0.6, 0.01)  # a real jolt: the picture moved and lined up
    assert s.felt(0.22, wait=0)[0]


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
    assert c("Turn your head to the top") == "up"
    assert c("look at the bottom") == "down"
    assert c("Fazly has been teaching you to turn your head. Can you look at him?") == "me"
    assert c("Fazly is there too. Try turning left, Bumble Q.") == "left"
    assert c("Turn your head and find him!") == "me"
    assert c("turn back to me") == c("find me") == "me"
    assert c("দিকে তাকাও।") == c("বাম্বল কিউ, দিকে তাকাও") == "left"  # the recogniser loses "বাঁ"
    assert c("দান দিকে তাকাও") == "right"
    assert c("কোন দিকে তাকাও") is None
    assert c("What can you see?") is None
    assert c("Turn on the lights") is None
    assert c("I left my key on the table") is None
    assert c("তোমার নাম কি?") is None
    # spoken English, heard with Bangla-accented spelling / English inflections
    assert c("Bumble will be turned right") == "right"
    assert c("টার্ন রাইট।") == "right"
    assert c("লেফটে তাকাও") == "left"
    assert c("ডাউন দিকে তাকাও") == "down"
    assert c("আপ দিকে তাকাও") == "up"
    assert c("আপনি কেমন আছেন?") is None  # \"আপ\" inside a word is not \"up\""


def test_really_turns_the_head_when_asked(monkeypatch):
    from pet import commands
    monkeypatch.setattr(commands, "SETTLE_SECONDS", 0)
    nobody = lambda: {"people": []}

    class Head:
        calls: list = []

        def turn(self, pan, tilt=0.0, seconds=0.3):
            self.calls.append((pan, tilt, seconds))

        def glide(self, pan, tilt=0.0, seconds=0.3, over=1.2):
            self.calls.append((pan, tilt, seconds))

    head = Head()
    note, kind = commands.perform("left", head, nobody)
    assert kind == "left" and "left" in note
    assert head.calls and head.calls[0][0] < 0 and head.calls[0][2] > 0  # panned left for a while
    head.calls.clear()
    assert commands.perform("me", head, nobody)[1] == "unseen"
    assert sum(p * s for p, _, s in head.calls) == pytest.approx(0)  # back where it began
    assert commands.perform("me", head, lambda: {"people": [[0.8, 0.2, 1.0, 1.0]]})[1] == "me"
    assert head.calls and head.calls[0][0] > 0  # turned right, towards the person on that side
    head.calls.clear()
    commands.perform("nod", head, nobody)
    assert len(head.calls) == 2 and sum(c[1] for c in head.calls) == 0  # down then back up
    # the sentence spoken after a move is fixed for every outcome, in both languages
    for k in ("left", "right", "up", "down", "around", "me", "centred", "unseen", "blind", "limit", "unsure", "nod", "shake", "failed"):
        assert commands.spoken(k, "en") and commands.spoken(k, "bn")


def test_never_claims_a_turn_the_picture_does_not_show(monkeypatch):
    from pet import commands
    monkeypatch.setattr(commands, "SETTLE_SECONDS", 0)
    nobody = lambda: {"people": []}
    assert commands.perform("right", None, nobody, lambda *_: False)[1] == "limit"
    assert commands.perform("right", None, nobody, lambda *_: None)[1] == "unsure"
    turns = []

    def at_the_right_end(pan, tilt, seconds):
        turns.append(pan)
        return pan < 0 or sum(p < 0 for p in turns) > sum(p > 0 for p in turns[1:])

    assert commands.perform("around", None, nobody, at_the_right_end)[1] == "around" and turns == [0.5, -0.5]
    turns.clear()
    assert commands.perform("me", None, nobody, at_the_right_end)[1] == "unseen"
    assert turns == [0.5] + [-0.5] * commands.SEARCH_STEPS + [0.5]  # nothing to undo for the blocked turn
    turns.clear()
    commands.perform("me", None, nobody, lambda pan, *_: turns.append(pan), last_seen=-1)
    assert turns == [-0.5, 0.5]  # starts on the side where someone was last seen


def test_sees_whether_the_head_turned():
    import time
    from pet import shake
    s = shake.Shake("http://127.0.0.1:1", "cam-1", watch=False)
    rng = np.random.default_rng(0)
    a, b = (rng.uniform(0, 255, (36, 64)).astype(np.float32) for _ in range(2))
    assert s.turned(None) is None
    s._picture = a
    assert s.turned(a + 2, wait=0) is False
    assert s.turned(b, wait=0) is True
    s._last_picture = time.monotonic() - shake.BLIND - 1
    assert s.turned(a, wait=0) is None and not s.sees()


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


def test_the_speaker_never_stops_streaming_while_the_voice_is_on_its_way(monkeypatch):
    import time

    from pet import camera
    from pet.camera import mulaw

    monkeypatch.setattr(camera, "TAIL_SECONDS", 0)
    sent = bytearray()

    class Sock:
        def sendall(self, data):
            sent.extend(data[16:])

    loud = np.full(160, 8000, np.int16)

    def slow():
        yield loud
        time.sleep(0.3)  # the next sentence is still being synthesised
        yield loud

    camera.Speaker._send(Sock(), slow(), None)
    packets = bytes(sent)
    assert len(packets) % 160 == 0 and len(packets) // 160 >= 15  # silence went out during the wait
    assert packets.count(mulaw(loud[:1])) == 320  # both loud packets arrived intact


@pytest.mark.parametrize("fails, part_said, tries, works", [(1, False, 2, True), (2, False, 3, True), (9, False, 3, False), (9, True, 1, True)])
def test_asks_the_voice_service_again_but_never_repeats_itself(monkeypatch, fails, part_said, tries, works):
    calls, heard = [], []

    def speak(sentence, *_):
        calls.append(sentence)
        if part_said:
            yield "Hi"
        if len(calls) <= fails:
            raise ConnectionError
        yield "Hi!"

    monkeypatch.setattr(voice, "speak", speak)
    monkeypatch.setattr(voice, "RETRIES", (0, 0))
    try:
        heard.extend(voice.pieces("Hi!"))
        worked = True
    except ConnectionError:
        worked = False
    expected = ["Hi"] if part_said else (["Hi!"] if works else [])
    assert (len(calls), worked) == (tries, works) and heard == expected


def test_speak_uses_the_old_puppy_like_edge_voice_when_selected(monkeypatch):
    monkeypatch.setattr(voice, "SPEAKER", "edge")
    monkeypatch.setattr(voice, "BABY", {"bn": 1.0, "en": 1.0})  # plain path: pitch is covered elsewhere
    monkeypatch.setattr(voice, "_key", lambda: "k")
    monkeypatch.setattr(voice, "_eleven", lambda *_: pytest.fail("edge was selected"))
    monkeypatch.setattr(voice, "_edge", lambda text, rate, pitch: iter([b"mp3"]))
    monkeypatch.setattr(voice, "decode", lambda chunks: ("audio", list(chunks)))
    assert voice.speak("হ্যালো!") == ("audio", [b"mp3"])


def test_speak_uses_the_elevenlabs_kid_voice_when_asked(monkeypatch):
    monkeypatch.setattr(voice, "SPEAKER", "elevenlabs")
    monkeypatch.setattr(voice, "_key", lambda: "k")
    monkeypatch.setattr(voice, "_eleven", lambda text, key: iter([b"ab", b"cd"]))
    monkeypatch.setattr(voice, "decode", lambda chunks: ("audio", list(chunks)))
    assert voice.speak("হ্যালো!") == ("audio", [b"ab", b"cd"])


def test_speak_falls_back_to_the_free_voice_when_elevenlabs_fails(monkeypatch):
    started = []

    def broken(text, key):
        raise OSError("offline")
        yield b""

    monkeypatch.setattr(voice, "SPEAKER", "elevenlabs")
    monkeypatch.setattr(voice, "BABY", {"bn": 1.0, "en": 1.0})
    monkeypatch.setattr(voice, "_key", lambda: "k")
    monkeypatch.setattr(voice, "_eleven", broken)
    monkeypatch.setattr(voice, "_edge", lambda text, rate, pitch: started.append((text, rate, pitch)) or iter([b"mp3"]))
    monkeypatch.setattr(voice, "decode", lambda chunks: ("audio", list(chunks)))
    assert voice.speak("hi") == ("audio", [b"mp3"])
    assert started == [("hi", 0, 0)]


def test_speak_uses_the_free_voice_without_a_key(monkeypatch):
    monkeypatch.setattr(voice, "SPEAKER", "elevenlabs")
    monkeypatch.setattr(voice, "BABY", {"bn": 1.0, "en": 1.0})
    monkeypatch.setattr(voice, "_key", lambda: "")
    monkeypatch.setattr(voice, "_eleven", lambda *_: pytest.fail("must not call ElevenLabs without a key"))
    monkeypatch.setattr(voice, "_edge", lambda text, rate, pitch: iter([b"mp3"]))
    monkeypatch.setattr(voice, "decode", lambda chunks: ("audio", list(chunks)))
    assert voice.speak("hi") == ("audio", [b"mp3"])


def test_baby_pitch_raises_the_edge_voice(monkeypatch):
    """The old Edge voice through ffmpeg's asetrate/atempo: same length, pitch x factor."""
    if not voice._ffmpeg():
        pytest.skip("no ffmpeg here")
    import av

    rate = 24000
    t = np.arange(rate, dtype=np.float32) / rate
    tone = (np.sin(2 * np.pi * 400 * t) * 9000).astype(np.int16)
    mp3 = io.BytesIO()
    with av.open(mp3, "w", format="mp3", options={"id3v2_version": "0", "write_xing": "0"}) as out:
        st = out.add_stream("mp3", rate=rate)
        for i in range(0, len(tone), 480):
            fr = av.AudioFrame.from_ndarray(tone[i:i + 480].reshape(1, -1), format="s16", layout="mono")
            fr.sample_rate = rate
            for p in st.encode(fr):
                out.mux(p)
        for p in st.encode(None):
            out.mux(p)
    monkeypatch.setattr(voice, "_edge", lambda text, r, p: iter([mp3.getvalue()]))
    parts = list(voice._baby_edge("হ্যালো", 0, 0, 1.25))
    pcm = np.concatenate(parts).astype(np.float32)
    win = 800
    est = []
    for s in range(0, len(pcm) - win, 400):
        fr = pcm[s:s + win] - pcm[s:s + win].mean()
        c = np.correlate(fr, fr, mode="full")[win - 1:]
        lo, hi = int(8000 / 900), int(8000 / 100)
        est.append(8000 / (lo + int(np.argmax(c[lo:hi]))))
    f0 = float(np.median(est))
    assert 400 < f0 < 650  # 400 Hz x 1.25 = 500 Hz
    assert abs(len(np.concatenate(parts)) / 8000 - len(tone) / rate) < 0.15  # length kept


def test_a_silent_voice_connection_is_hedged(monkeypatch):
    import time as _time

    calls = []

    def stream(text, rate, pitch):
        n = len(calls)
        calls.append(n)
        if n == 0:
            _time.sleep(2.5)  # the first connection stalls, like Edge sometimes does
        yield f"audio{n}".encode()

    monkeypatch.setattr(voice, "_edge_stream", stream)
    monkeypatch.setattr(voice, "HEDGE_SECONDS", 0.2)
    t0 = _time.time()
    assert list(voice._edge("hi", 0, 0)) == [b"audio1"]
    assert _time.time() - t0 < 1.5 and len(calls) >= 2


def test_answers_in_the_language_it_is_spoken_to():
    from pet import main as petmain
    assert petmain.LANGUAGES == {"en": "English", "bn": "Bangla"}
    assert "Reply only in the language the note names" in brain.PERSONA
    assert "বাম্বল কিউ হাজির" in brain.PERSONA and "Buzz buzz, Bumble Q is here!" in brain.PERSONA
    assert "Buzz buzz" in petmain.INTRO["en"] and "রোবট পোষ্য" in petmain.INTRO["bn"]


def test_a_players_new_word_is_not_taken_for_its_own_echo():
    from pet.ears import echo
    assert not echo("My word is turtle.", "Yay! My word is elephant, your turn!")
    assert not echo("The next word is turtle", "The next word is elephant")
    assert echo("My word is elephant", "Yay! My word is elephant. Your turn!")  # a sentence before the last
    assert echo("My word is elephants", "My word is elephant!")  # its own voice, slightly misheard


def _brain(tmp_path, *answers):
    sent, left = [], iter(answers)
    return brain.Brain("k", lambda body: (sent.append(body), [next(left, "Okay!")])[1], brain.Memory(tmp_path / "m.json")), sent


def test_brain_is_told_who_said_each_turn(tmp_path):
    b, sent = _brain(tmp_path)
    list(b.talk("My word is elephant", [], voice="Voice 1"))
    b.remember("look left", "Okay, I turned!", "Voice 1")
    b.remember("wait", voice="Voice 1")
    list(b.talk("turtle", [], voice="Voice 2, Claude"))
    list(b.talk("what was the last word?", [], voice="Voice 1"))
    heard = [m["content"] for m in sent[-1]["messages"] if m["role"] == "user"]
    assert heard[:4] == ["[Voice 1] My word is elephant", "[Voice 1] look left", "[Voice 1] wait", "[Voice 2, Claude] turtle"]
    assert heard[4].endswith("\n[Voice 1] what was the last word?")


def test_brain_does_not_say_the_speaker_labels_aloud(tmp_path):
    b, sent = _brain(tmp_path, "[Voice 2, Claude] Your turn, Claude!", "[Voice 1] PASS")
    assert list(b.talk("turtle", [], voice="Voice 2, Claude")) == ["Your turn, Claude!"]
    assert list(b.talk("the server is down", [], named=False, voice="Voice 1")) == []
    assert [m["content"] for m in b._history] == ["[Voice 2, Claude] turtle", "Your turn, Claude!"]


def test_what_is_taught_is_kept_with_the_name_of_who_said_it(tmp_path):
    b, sent = _brain(tmp_path, "Yes please!", "May I remember your face?", "Yay!", '{"learn_face": {"name": "Claude"}}')
    list(b.talk("hello", [], voice="Voice 2, Claude"))
    list(b.talk("my name is Claude", [], voice="Voice 2, Claude"))
    list(b.talk("yes", [], voice="Voice 2, Claude"))
    assert b.learn("yes", "Voice 2, Claude")[2]["name"] == "Claude"  # still knows which question the yes was for
    assert sent[-1]["messages"][1]["content"].endswith("NEW WORDS:\n[Voice 2, Claude] yes")


def test_a_passing_voice_does_not_push_out_a_named_player(monkeypatch):
    from pet import speakers
    monkeypatch.setattr(speakers, "MOST", 2)
    voices, clip = _voices(monkeypatch)
    assert voices.who(clip([1, 0, 0, 0]), "My name is Claude") == "Claude"
    voices.who(clip([0, 1, 0, 0]), "a video")
    voices.who(clip([0, 0, 1, 0]), "another video")
    assert voices.who(clip([1, 0, 0, 0]), "turtle") == "Claude"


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
    assert voices.who(clip([0, 1, 0]), "My name is Claude.") == "Claude"
    assert voices.who(clip([1, 0.2, 0]), "elephant") == "Voice 1"
    assert voices.who(clip([0.2, 1, 0], 0.6), "turtle") == "Claude"  # one word is enough once known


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


def test_knows_its_origin_story():
    for part in ("loved to jump", "a car hit you", "Rabby saved you", "going out into nature", "your only friend is Treeeno"):
        assert part in brain.PERSONA
