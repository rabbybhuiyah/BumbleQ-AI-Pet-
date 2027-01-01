"""He must not hear himself, and must still hear people."""
import time

import numpy as np
import pytest

from pet import camera, main
from pet.ears import RATE, echo
from test_pet_mood import body, spoken  # noqa: F401

LINE = "Hey! I am Bumble Q, not Mumblebee, but close! What are we up to?"


@pytest.mark.parametrize("heard", ["up to?", "close", "to", "we up to", "What are we up to?", "হোয়াট আর উই আপ টু", "আর উই আপ টু?"])
def test_leftovers_of_his_last_words_are_dropped_just_after_he_stops(heard):
    assert echo(heard, LINE, since=1.0)


@pytest.mark.parametrize("heard", ["Yes", "no", "Stop!", "Okay", "হ্যাঁ", "না", "থামো", "Bumble Q", "বাম্বল কিউ", "turtle",
                                   "আমি ভাত খাব", "তুমি কেমন আছো?", "Let us play a game", "I am Rabby"])
def test_people_get_through_just_after_he_stops(heard):
    assert not echo(heard, LINE, since=0.5)


def test_short_words_count_as_leftovers_only_for_a_moment():
    assert not echo("close", LINE, since=5.0)
    assert not echo("close", LINE)  # when nobody knows how long ago he spoke


def test_a_quick_answer_to_his_own_question_is_not_an_echo():
    assert not echo("Yes", "Yes yes, I am here!", since=0.2)
    asked = "Nice to meet you! May I remember your face? If you are a kid, a grown-up has to say yes."
    assert not echo("Yes, you may", asked, since=0.4) and echo("has to say yes", asked, since=0.4)
    assert not echo("Tea", "Do you like tea or coffee?", since=0.8)
    assert not echo("Coffee", "Do you like tea or coffee?", since=0.8)
    assert echo("like tea", "I also like tea", since=0.8)


def test_a_players_word_gets_through_just_after_he_stops():
    assert not echo("My word is turtle.", "Yay! My word is elephant, your turn!", since=0.4)
    assert not echo("turtle", "Yay! My word is elephant, your turn!", since=0.4)


def test_bangla_that_sounds_like_other_english_is_kept():
    assert not echo("আমার নাম রাব্বি", LINE, since=0.5)
    assert echo("হাউ আর ইউ টুডে", "Hello there! How are you today?", since=0.5)


def test_he_stays_deaf_until_the_last_sound_is_played_not_until_it_is_made(monkeypatch):
    """His sentences are made much faster than they are played."""
    monkeypatch.setattr(camera, "TAIL_SECONDS", 0.05)
    sent, ended = [], []

    class Sock:
        def sendall(self, data): sent.append(time.monotonic())

    made = []

    def quick():
        for _ in range(3):
            made.append(time.monotonic())
            yield np.full(1600, 8000, np.int16)  # 0.2 s each

    camera.Speaker._send(Sock(), quick(), None, lambda: ended.append(time.monotonic()))
    assert len(ended) == 1
    assert ended[0] - made[-1] > 0.4  # long after the last piece was ready
    assert sent[-1] >= ended[0]  # the silence after it is not waited for


def test_he_listens_while_he_speaks_and_knows_when_his_voice_ended(body, monkeypatch):
    pet, fake, clock = body
    heard = []
    fake.deafen = lambda: heard.append("deaf")
    fake.listen = lambda after=0: heard.append(("listen", after))

    def play(pieces, stop=None, ended=lambda: None):
        list(pieces)
        heard.append("all made")
        clock[0] += 7
        ended()
    fake.play = play
    pet.say("One sentence. Another sentence.")
    assert heard == ["all made"]  # full duplex: it never stops its ears while it talks
    assert pet.quiet_since == clock[0]  # and it still knows when its voice really ended


def test_someone_speaking_over_it_stops_the_voice(body):
    pet, fake, clock = body
    stop = main._Event()
    pet._saying = stop
    pet.heard("Bumble Q, wait a moment")
    assert stop.is_set()  # broken in on: the voice was told to stop at once
    pet._saying = None
    pet.interrupt()  # harmless when it is not talking


def test_a_late_leftover_does_not_reach_his_brain(body):
    pet, fake, clock = body
    fake.answer = "I am Bumble Q, not Mumblebee, but close!"
    pet.heard("Bumble Q, hello")
    fake.did.clear()
    clock[0] += 1
    pet.heard("but close")
    assert not fake.did
    pet.heard("Yes!")
    assert [d[1] for d in fake.did if d[0] == "reply"] == ["Yes!"]


def test_the_time_a_phrase_began_counts_not_when_it_was_understood(body):
    pet, fake, clock = body
    pet.last_said, pet.quiet_since = "Shall we count to three", clock[0] - 9.0
    phrase = np.full(int(8.2 * RATE), 0.05, np.float32)  # it began soon after he stopped, and was long
    assert pet._since_he_spoke(phrase) < 1.0
    assert pet._since_he_spoke("words") == 9.0


def test_the_hum_of_his_own_motor_is_not_a_voice(body):
    pet, fake, clock = body
    pet.loudness.heard, pet.loudness.usual = 0.008, 0.1
    fake.is_still = False
    faint = np.full(RATE, 0.008, np.float32)
    fake.text = lambda phrase: "হ্যাঁ" if isinstance(phrase, np.ndarray) else phrase
    pet.heard(faint)
    assert not fake.did
    fake.is_still = True
    pet.heard(faint)
    assert not fake.did  # one word from almost nothing: made up from noise, as his log showed
    fake.text = lambda phrase: "can you hear me"
    pet.heard(faint)
    assert fake.did  # someone far away, saying a whole sentence


def test_the_measured_delay_is_used_when_there_is_one(tmp_path, monkeypatch):
    file = tmp_path / "camera-measured.json"
    monkeypatch.setattr(main, "MEASURED", file)
    assert main.echo_seconds() == main.ECHO_SECONDS
    file.write_text('{"echo_seconds": 1.4}')
    assert main.echo_seconds() == 1.4
    for nonsense in ('{"echo_seconds": 90}', '{"echo_seconds": "x"}', "[", "[]"):
        file.write_text(nonsense)
        assert main.echo_seconds() == main.ECHO_SECONDS


def recogniser(english, **written):
    """A recogniser whose models "hear" fixed words: language=(text, how sure)."""
    from types import SimpleNamespace

    from pet.ears import Transcriber
    t = Transcriber.__new__(Transcriber)

    class Model:
        def __init__(self, language): self.language = language
        def detect_language(self, audio, **_): return "", 0, [("en", english), ("bn", 1 - english)]

        def transcribe(self, audio, language, **_):
            text, sure = written[self.language]
            return [SimpleNamespace(text=text, avg_logprob=sure, no_speech_prob=0.1)], None

    t._model, t._models = Model("en"), {"en": Model("en"), "bn": Model("bn")}
    return t.text(np.zeros(RATE, np.float32))


@pytest.mark.parametrize("english, en, bn, expected", [
    (0.9, ("Field cold", -0.3), ("ফিল্ড কোল্ড", -0.3), "Field cold"),
    (0.3, ("Field cold", -0.3), ("ফিল্ড কোল্ড", -0.6), "Field cold"),  # doubtful: the surer one
    (0.3, ("I me cool", -0.9), ("আমি খুব", -0.6), "আমি খুব"),
    (0.3, ("Ami bhalo", -0.5), ("আমি ভালো", -0.45), "আমি ভালো"),  # not clearly surer, so it stays Bangla
    (0.05, ("Field cold", -0.1), ("আমি ভালো", -0.6), "আমি ভালো"),  # clearly not English
    (0.05, ("", 0), ("হ্যাঁ", -1.6), ""),  # made up from noise
    (0.05, ("", 0), ("ুবার।", -0.5), "বার।"),  # a vowel sign left without its letter
])
def test_english_is_not_written_down_as_bangla(english, en, bn, expected):
    assert recogniser(english, en=en, bn=bn) == expected


def test_a_second_microphone_hears_words_while_the_camera_still_feels_taps(monkeypatch):
    from pet import ears
    started = []
    monkeypatch.setattr(ears.threading.Thread, "start", lambda self: started.append(self._args))
    e = ears.Ears("rtsp://camera", mic="tcp://pi:9000")
    assert started == [(), (True,)]  # the camera's own microphone, and the better one elsewhere
    for level in [0.003] * 6 + [0.5] + [0.003] * 20:
        e._knocked(np.full(1024, level, np.float32))
    e._heard(np.full(1024, 0.5, np.float32))
    hears = e.phrases()
    assert next(hears).count == 1
    while not e._knocks.empty():
        e._knocks.get()
    e.deafen()
    e._knocked(np.full(1024, 0.5, np.float32))
    assert e._knocks.get() is None  # its own voice is not a tap


def test_the_other_microphones_copy_of_the_same_words_is_dropped(monkeypatch):
    from pet import ears
    monkeypatch.setattr(ears.threading.Thread, "start", lambda self: None)
    e = ears.Ears("rtsp://camera", mic="tcp://pi:9000")
    assert e._worth(False)  # the camera's microphone heard it first: answered
    assert not e._worth(True)  # the better microphone's copy, a moment later: dropped
    e._heard(np.full(1024, 0.5, np.float32), extra=True)
    e._heard(np.full(1024, 0.5, np.float32))
    assert e._extra.get_nowait() is not None and e._blocks.get_nowait() is not None  # both microphones feed speech
