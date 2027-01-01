"""Bumble Q, the talking robot pet.

    python -m pet.config    once, to save your keys
    python -m pet.main      then say "Bumble Q" near the camera

Speech and voices are recognised on this computer. The words, a label for the voice ("Voice 2,
Claude") and the names of what it sees go to DeepSeek with what it remembers, and its replies are spoken
by a kid's voice from ElevenLabs. Bangla is its first language.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import queue
import random
import re
import threading
import time
import traceback
import urllib.error
from collections import deque
from datetime import datetime
from threading import Event as _Event
from collections.abc import Iterable, Iterator
from itertools import chain
from pathlib import Path

import numpy as np

from agent.control import Guard
from agent.uplink import Uplink

from . import commands, config, faces, idle, meet, phone, rules, salat, settings, status, things, turns, voice
from .brain import Brain
from .memory import TALKS, Memory, Talks
from .camera import Head, Speaker
from .events import FILE as EVENTS, Events
from .ears import RATE, Ears, Tapped, Loudness, Transcriber, called, comforting, echo, explicit, only_name, scolding, wants_quiet
from .follow import Follower, Presence, look, step
from .shared import Shared
from .mood import ANNOYED, HURT, SLEEPY, Mood
from .panel import Panel
from .people import People
from .shake import Shake
from .sight import Novelty, where
from .sounds import sound
from .speakers import UNSURE, Voices

log = logging.getLogger("pet")
AWAKE_SECONDS = 45.0  # after a reply, how long it keeps listening without its name
# The camera turns its microphone off while its speaker plays, about this long after the last sound was
# sent. What still comes back is caught by echo().
ECHO_SECONDS = 0.9
MEASURED = Path(__file__).resolve().parents[1] / "camera-measured.json"  # written by `python -m pet.measure`
HELD_SECONDS = 2.0  # how long it waits for the rest of a sentence
HELD_LONGEST = 8.0  # and at most, when the room itself is noisy
BREAK_IN = 0.45  # how sure it must be of words it hears while it talks, 0 to 1; noise is less sure
ALONE_SECONDS = 120.0  # nobody seen or heard for this long: it goes to sleep
ASK_AGAIN = 60.0  # seconds between two questions about a sound or a movement
NOISE = 0.03  # a sound softer than this is not worth asking about
WHAT_SOUND = ("Ooh! What was that sound?", "Did you hear that? What is it?", "Hey, what made that noise?")
WHAT_MOVES = ("Ooh, something moved! What are you doing?", "I see you moving! Where are you going?", "What are you up to over there?")
UNANSWERED = 3  # after this many remarks without an answer it waits until someone talks to it
POLITE_SECONDS = 12.0  # it says nothing by itself this soon after anyone nearby spoke
INTRO = {"en": "Buzz buzz, Bumble Q is here! I am your little robot pet. Say Bumble Q when you want to talk to me.",
         "bn": "বাজ বাজ, বাম্বল কিউ হাজির! আমি তোমার ছোট্ট রোবট পোষ্য। আমার সাথে কথা বলতে চাইলে বাম্বল কিউ বলো।"}
BYE = {"en": "Okay, nap time!", "bn": "আচ্ছা, আমি চুপ করলাম!"}
AWAY = (0.5, 0.0, 0.8)  # how far it turns away when it sulks: pan, tilt, seconds
EAR = (0.0, 0.5, 0.35)  # and how it tilts its head, as if it held a phone
# Just its name was called: said at once from lines kept ready (no think, no wait), then it listens.
NOTICE = {"en": ("Assalamu alaikum! I am listening!", "Assalamu alaikum! What is it?", "Assalamu alaikum! I am here!"),
          "bn": ("হ্যাঁ? বলো!", "উঁহুঁ? কী বলবে?", "হ্যাঁ হ্যাঁ, আমি এখানেই আছি!")}
# A tap on its head: a quick, instant little yelp — not a phone, and never a ringing pretend call.
OUCH = ("Ouch, that hurt!", "Hey, who tapped my head?", "Hee hee, that tickles!", "Oof! Easy, I am only little!",
        "Whoa whoa, my head is spinning!")
# Missing Rabby: after a while without seeing its owner, it looks for him, then cries for him.
MISS_SECONDS = 600.0
CRY_SECONDS = 1800.0
MISSING = ("Rabby? Where are you? I cannot see you anywhere!", "Rabby, are you still there? I miss you.")
MISSING_CRY = ("Rabby... where did you go? Please come back, I miss you so much!",
               "Rabby, come back... I am all alone without you.")
# A random question about a new thing it has never seen, before it learns what to call it.
ASK_THING = ("Oh! A new {label} — what is it called?",
             "I have never seen this {label} before! What is it?",
             "What is that {label}? Is it new? Tell me what to call it!",
             "Look, a {label} I do not know! What is its name?")
# Shouted at: it cries (a sound), then says one of these, and stays teary until someone is kind to it.
CRY = ("Waaah! You shouted at me! My little wires are all wobbly now!", "Waaah! That was so loud! I am only a tiny robot!",
       "Waaah! Please do not be angry! I will be good, I promise, I promise!")
COMFORTED = ("Sniff. Okay. Can I have a hug? You have to do the arms part.", "Sniff, sniff. I feel better. But you owe me one joke!",
             "Sniff. I forgive you. My tears were only battery water anyway.")
# A head movement chosen on the panel, in the words someone would have said.
MOVES = {"left": "Look left.", "right": "Look right.", "up": "Look up.", "down": "Look down.", "around": "Look around.",
         "me": "Look at me.", "nod": "Nod your head.", "shake": "Shake your head."}
DANCE = [(0.5, 0.3, 0.3), (-0.5, -0.3, 0.6), (0.5, 0.3, 0.6), (-0.5, -0.3, 0.6), (0.5, 0.3, 0.3),
         (0.0, 0.5, 0.25), (0.0, -0.5, 0.5), (0.0, 0.5, 0.25)]  # pan, tilt, seconds; it ends where it began
DANCING = ("Boop, beep, boop! Look at my moves! I have no feet, so I dance with my neck.", "Shake it, shake it, tiny robot! Ta-da! Did you clap?",
           "This one is called the wobbly antenna! One, two, beep, boop!")
LANGUAGES = {"en": "English", "bn": "Bangla"}
SEARCHING = {"en": "Let me find you!", "bn": "দাঁড়াও, তোমাকে খুঁজছি!"}
GREET_AGAIN = 1800.0  # seconds until it greets the same person by name again
FACE_SECONDS = 4.0  # how long it looks for a face it knows before it introduces itself
# Rabby's wife, a doctor and its dearest friend, has a hello of her own, and nobody else gets it. It is not in capitals: the voice
# would spell "APU" letter by letter.
DEAREST = {"trina", "treena", "treenaa", "treeno", "treenoo", "treeno apu", "treeeno", "treeenoo"}
HELLO_DEAREST = "Hello! Treenaa Apu!! You are looking very pretty! Come hug me!"
HELLO = {"en": ("{}! It's you! I know that face!", "Buzz buzz! Hello {}, I was hoping it was you!", "Look who is here! Hi {}!"),
         "bn": ("আরে, {}! তোমাকে দেখেই চিনে ফেলেছি!", "{} এসেছে! কী মজা!", "এই যে {}! আমি তোমার কথাই ভাবছিলাম!")}
STRANGE_SECONDS = 4.0  # how long an unknown face must stay in view before it asks who that is
JOINED = 4  # times a voice must be heard with one known face alone in view before it counts as that person's
# Asked by voice to forget. It is final, so it asks once more, and only does it for the person themselves.
FORGET_ME = re.compile(r"\bforget (?:all |everything )?(?:you know )?(?:about )?me\b|\bforget who i am\b|আমাকে (?:একদম |পুরো )?ভুলে যা|আমার (?:সব|সবকিছু|সব কিছু) ভুলে যা", re.I)
FORGET_THAT = re.compile(r"\bforget (?:that|it|this|what i (?:just )?(?:said|told you))\b(?! \w+ing)|^\W*(?:\S+ ){0,2}(?:এটা|ওটা|এইটা|সেটা) ভুলে যা", re.I)
SURE = "Forget you, {}? Your name, your face, your voice and everything you told me? I cannot undo it. Are you sure?"
GONE = "All gone. It was lovely to know you! Wait, who are you?"
NOT_GONE = "Phew! I am keeping you, {}."
WHO_ASKS = "I am not sure who you are, so I do not know whom to forget. Come close so I can see you, or ask on my dashboard page."
MAY_VOICE = "{}, I know your face now! May I remember your voice too, so I know you in the dark?"
VOICE_KEPT = {True: ("Yay! Now I know you by ear, {}!",), False: ("Okay, {}! I will only use my eyes, then.",)}
FACE = {  # how learning a face went; fixed words, so they are always true
    "learned": {"en": "Click! {0}'s face is in my memory now. Next time I will say hello first!",
                "bn": "ক্লিক! {0}-এর মুখটা এখন আমার মনে আছে। পরের বার আমিই আগে হ্যালো বলব!"},
    "nobody": {"en": "I want to remember {0}'s face, but I cannot see it. Come close, look at me, and ask me again!",
               "bn": "{0}-এর মুখটা মনে রাখতে চাই, কিন্তু দেখতে পাচ্ছি না। কাছে এসে আমার দিকে তাকাও, তারপর আবার বলো!"},
    "many": {"en": "I see more than one face, and I do not want to mix you up. Only {0}, please, then ask me again!",
             "bn": "আমি একটার বেশি মুখ দেখছি, গুলিয়ে ফেলব যে! শুধু {0} সামনে থাকো, তারপর আবার বলো!"},
    "blurry": {"en": "Wiggly wiggly! I could not get a good look at {0}. Hold still and ask me again!",
               "bn": "এত নড়লে দেখি কী করে! {0}, একটু স্থির হয়ে আবার বলো!"},
    "known": {"en": "Hmm, I know this face as {1}! If that is wrong, tell me to forget {1}'s face.",
              "bn": "হুম, এই মুখটা তো আমি {1} নামে চিনি! ভুল হলে বলো, {1}-এর মুখ ভুলে যাও।"},
    "off": {"en": "I cannot learn faces yet, my face glasses are missing!", "bn": "আমি এখনো মুখ চিনতে শিখিনি!"},
    "forgot": {"en": "Okay, I forgot {0}'s face.", "bn": "আচ্ছা, {0}-এর মুখটা ভুলে গেলাম।"},
    "unknown": {"en": "I never learned {0}'s face, so there is nothing to forget!", "bn": "{0}-এর মুখ তো আমি শিখিইনি!"},
}
SORRY = {"en": "Oops, my brain got a little fuzzy. Can you say that again?",
         "bn": "উফ, আমার মাথা একটু গুলিয়ে গেছে। আবার একবার বলবে?"}



def echo_seconds() -> float:
    """How long after its last sound the pet stays deaf: as measured on this camera, if it was."""
    try:
        seconds = json.loads(MEASURED.read_text(encoding="utf-8"))["echo_seconds"]
        return float(seconds) if type(seconds) in (int, float) and 0.3 <= seconds <= 4 else ECHO_SECONDS
    except (OSError, ValueError, KeyError, TypeError):
        return ECHO_SECONDS


class Pet:
    """Everything Bumble Q does with what it hears, sees and feels."""

    def __init__(self, *, head, speaker, brain, ears, transcriber, follower, shake, see, live, faces=None, voices=None, people=None, events=None,
                 may_move=lambda: True, tracking=lambda: "talking") -> None:
        self.may_move, self.tracking = may_move, tracking  # what the panel allows
        if hasattr(transcriber, "ahead"):
            ears.early = transcriber.ahead  # words are looked at from the first moment of silence
        self.head, self.speaker, self.brain, self.ears = head, speaker, brain, ears
        self.transcriber, self.follower, self.shake, self.see, self.live = transcriber, follower, shake, see, live
        now = time.monotonic()
        self.mood, self.idle = Mood(now), idle.Idle(now)
        self.events = events or Events()  # what it saw and did: kept apart from what it remembers
        self.sure: tuple[float | None, float | None] = (None, None)  # how sure it is of the words it is answering, and how long they took
        self.tidy_at = now + 60.0  # when it next cleans up its memory
        self.presence, self.novelty = Presence(), Novelty()
        self.voices = voices  # tells who is talking by their voice, if it can
        self.phone, self.turned_away = phone.Phone(), 0  # which way it turned its back: -1, 1 or 0
        self.known = people  # one record for everyone who let it remember them
        self.meeting: meet.Meeting | None = None  # it is getting to know someone
        self.strange_since: float | None = None  # since when a face it does not know has been in view
        self.together: dict[str, dict[str, int]] = {}  # voice: how often it was heard with one known face alone in view
        self.voice_asked: dict[str, float] = {}  # name: when it asked to remember their voice
        self.may_voice: tuple[str, str, float] | None = None  # voice, name, until when it waits for the answer
        self.may_forget: tuple[str, str, float] | None = None  # voice, name, until when it waits for the answer
        self.faces, self.greeted = faces, {}  # name: when it last greeted or talked with them
        self.greet_by: float | None = None  # someone arrived, and by then it introduces itself
        self.news: queue.SimpleQueue[str] = queue.SimpleQueue()  # to say at the next quiet moment
        self.last_said, self.awake_until, self.people = "", 0.0, 0
        self.quiet_since = float("-inf")  # when its last sound ended
        self.echo_seconds = echo_seconds()
        self.saw_before = True
        self.saw_owner_at = now  # the last time it saw its owner Rabby
        self.missed_at = 0.0  # when it last asked where he was
        self.cried_at = 0.0  # when it last cried for him
        self.unfinished = ""  # words it held back an answer to, because they went on
        self.unfinished_voice = ""  # and who said them
        self.loudness = Loudness()
        self.held_at = 0.0
        self.someone_at = time.monotonic()  # when it last saw or heard anybody
        self.noise_at = self.wondered_at = float("-inf")  # a sound without words; its last question about one, or a movement
        self.person_at = head.panned  # which way it looked when it last saw someone
        # It understands Bangla and English but always speaks English, so its own language is fixed.
        self.chat_at, self.unanswered, self.language, self.voices_at = 0.0, 0, "en", float("-inf")
        self.orders: queue.SimpleQueue[tuple[str, str]] = queue.SimpleQueue()  # from the panel, done one by one
        self.born, self.replies, self.cries, self.taps = now, 0, 0, 0
        self.doing = ""  # "thinking" or "speaking"
        self._saying: _Event | None = None  # set while a voice plays; setting it stops the voice
        self._voices: dict[_Event, _Event] = {}  # every voice not over yet, and what makes it end after its sentence
        self.said_before = ""  # the words of a voice that is still finishing its sentence
        self.things = things.Things()  # the names it was told for things it sees, kept for life
        self.asking_thing = ""  # the detector label it is waiting for a name of
        self.salat = salat.Salat()  # the five daily prayers, for a reminder 5 minutes before each
        self.talk: deque[dict] = deque(maxlen=40)  # what was said with it lately, for its owner's panel only
        self.moods: deque[tuple[float, str]] = deque([(now, self.mood.name)], maxlen=200)
        self._apply_settings()
        self._plan_chat(now)

    def run(self) -> None:
        for phrase in self.ears.phrases():
            if phrase is None:
                self.look_around()
            elif isinstance(phrase, Tapped):
                self.touched(*phrase)
            else:
                self.heard(phrase)

    def state(self) -> dict:
        """For the status page. Never what anyone said."""
        mood = self.mood
        return {"mood": mood.name, "light": mood.style.light, "mood_seconds": round(time.monotonic() - mood.since),
                "resting": mood.resting, "listening": time.monotonic() < self.awake_until, "people": self.people,
                "eyes": self.shake.sees(),
                "settings": vars(self.live.now)}

    def _said(self, who: str, text: str) -> None:
        self.talk.append({"who": who, "text": text, "at": time.monotonic()})

    @contextlib.contextmanager
    def _busy(self, doing: str) -> Iterator[None]:
        before, self.doing = self.doing, doing
        try:
            yield
        finally:
            self.doing = before

    def obey(self, order: str, words: str = "") -> None:
        """Does what its owner asked on the panel."""
        now = time.monotonic()
        log.info("asked on the panel: %s", order)
        if order == "say":
            self.say(words)
        elif order == "ask":
            self.sure = (1.0, None)  # typed, so there is no doubt about the words
            self._answer(words, named=True, may_wait=False)
        elif order == "move":
            self._said("You", MOVES[words])
            self.say(self._move(words, MOVES[words]))
        elif order == "scold":
            self._hurt("Bad robot!")
        elif order == "sorry":
            self._cheer_up("I am sorry. You are a good robot.")
        elif order in ("tickle", "tap"):
            self._rung(int(words or 1))
        elif order == "dance":
            self._dance()
        elif order == "ring":
            self._rung(1, call=True)
        elif order == "sleep":
            self._answer("go to sleep", named=True, may_wait=False)
        elif order == "wake":
            self.mood.comforted(now)
            self.say(INTRO[self.language], "hello")

    def say(self, text: str | Iterable[str], noise: str | None = None) -> None:
        """Speaks; the sentences may still be arriving. The voice plays in its own thread, so the pet
        keeps listening while it talks (full duplex) and can be interrupted — see interrupt(). If it is still talking,
        it finishes that sentence first."""
        self.said_before = self.last_said if self._voices else ""
        for enough in list(self._voices.values()):
            enough.set()
        self.last_said, mine = "", []
        stop, enough = _Event(), _Event()
        # Whatever it just said (greeting, ouch, chatty remark, answer) opens a conversation window:
        # the person can answer back without saying its name again.
        self.awake_until = max(self.awake_until, time.monotonic() + AWAKE_SECONDS)

        def sentences() -> Iterator[str]:
            for sentence in [text] if isinstance(text, str) else text:
                if stop.is_set() or enough.is_set():
                    continue  # not said, but read to its end: only then does the brain remember the talk
                mine.append(sentence)
                if self._saying is stop:
                    self.last_said = " ".join(mine)
                log.info("Bumble Q (%s): %s", self.mood.name, sentence)
                yield sentence

        def ended() -> None:  # its last sound is out
            self.quiet_since = time.monotonic()

        style = self.mood.style
        first = [sound(noise)] if noise and self.live.now.sounds else []
        self._saying, self._voices[stop] = stop, enough

        def play() -> None:
            before, self.doing = self.doing, "speaking"
            try:
                spoken = chain(first, turns.ahead(voice.pieces(sentences(), style.rate, style.pitch, stops=True)))
                turns.give_way(self._someone_talking, stop)
                if stop.is_set() or enough.is_set():  # they went on, and what it was about to say no longer fits
                    mine.clear()
                    if self._saying is stop:
                        self.last_said = ""
                else:
                    self.speaker.play(turns.sentences(spoken, voice.FULL_STOP, stop, enough), stop=stop, ended=ended)
            except Exception as exc:  # a lost voice service or camera must not end the pet
                log.warning("could not speak: %s", type(exc).__name__)
                log.info("%s", traceback.format_exc())
                ended()
            finally:
                self.doing = before
                self._voices.pop(stop, None)
                if self._saying is stop:
                    self._saying = None
                if mine:
                    self.replies += 1
                    self._said("Bumble Q", " ".join(mine))
                self.idle.busy(time.monotonic())
                self._plan_chat(time.monotonic())
        threading.Thread(target=play, daemon=True).start()
        if hasattr(self.ears, "speaking") and hasattr(self.transcriber, "glimpse"):
            turns.watch(self.ears.speaking, lambda: self._saying is not stop or stop.is_set(), self._broken_in, RATE)

    def _broken_in(self, clip) -> bool:
        """Stops talking as soon as it understands that someone calls it or says stop, before they have finished."""
        text, _ = self.transcriber.glimpse(clip)
        if not text or echo(text, self._own_words(), 0.0, talking=True) or not self._stopped_by(text):
            return False
        self.interrupt()
        return True

    def _own_words(self) -> str:
        return f"{self.said_before} {self.last_said}".strip()

    def _stopped_by(self, text: str) -> bool:
        """Only its name and "stop" cut it off, and not when it is saying them itself. For anything else it finishes its
        sentence: rooms are full of talk and noise that is not meant for it."""
        own = self._own_words()
        return called(text) and not called(own) or wants_quiet(text) and not wants_quiet(own)

    def _talking(self) -> bool:
        return any(not stop.is_set() for stop in {*self._voices, self._saying} if stop is not None)

    def interrupt(self) -> None:
        """Stops what it is saying right now: someone spoke over it."""
        talking = [stop for stop in {*self._voices, self._saying} if stop is not None and not stop.is_set()]
        for stop in talking:
            stop.set()
        if talking:
            self.quiet_since = time.monotonic()
            log.info("(broken in on: it stops talking)")

    def look_around(self) -> None:
        """About once a second, when nobody is speaking."""
        self._apply_settings()
        talking = self._talking()  # it says nothing by itself before it has finished
        if not talking and (prayer := self.salat.due(datetime.now())) and not self.mood.resting:
            self.salat.done(prayer)
            self.say(f"Rabby, {prayer} is in five minutes. Time to pray — Alhamdulillah!")
            return
        if self.mood.name != self.moods[-1][1]:
            self.events.did("mood", now=self.mood.name, before=self.moods[-1][1])
            self.moods.append((time.monotonic(), self.mood.name))
        if not self.orders.empty():
            self.obey(*self.orders.get())
            return
        if self.unfinished and time.monotonic() - self.held_at >= (HELD_LONGEST if self.ears.voice_now() else HELD_SECONDS):
            text, self.unfinished = self.unfinished, ""  # nothing more came, so it answers what it heard
            self._answer(text, named=True, may_wait=False, voice=self.unfinished_voice)
            return
        if not talking and not self.news.empty() and not self.ears.voice_now():
            self.say(self.news.get())
            self.awake_until = time.monotonic() + AWAKE_SECONDS
            return
        if self.brain.talk_ended():
            threading.Thread(target=self._summarise, daemon=True).start()
        if time.monotonic() >= self.tidy_at:
            self.tidy_at = time.monotonic() + 3600.0  # the exact time is set when it is done
            threading.Thread(target=self._tidy, daemon=True).start()
        sees = self.shake.sees()
        if sees != self.saw_before:
            log.warning("the picture is back" if sees else "no picture from the camera")
            self.saw_before = sees
        now, mood, before = time.monotonic(), self.mood, self.mood.name
        seen = self.see()
        people = seen["people"]
        self.people = len(people)
        if self.head.still():
            self.events.saw(seen["objects"], len(people), [name for name, _ in self._who()], now)
        if people:
            self.person_at = self.head.panned
        arrived = self.presence.arrived(bool(people), now)
        # While its head turns everything looks new and moving, so only people count then.
        new = self.novelty.new(seen["objects"], now) if self.head.still() else []
        if people:
            self.someone_at = now
        alone = now - self.someone_at >= ALONE_SECONDS
        if people or not alone and (new or self.shake.moving()):  # a curtain does not wake it when nobody is there
            mood.noticed(now, new=arrived or bool(new))
        if alone and mood.name != SLEEPY and not mood.sulking:
            log.info("nobody is around, so it goes to sleep")
            mood.doze(now)
        mood.update(now)
        if mood.name != before:
            log.info("mood: %s", mood.name)
        if mood.resting or not sees or mood.sulking:
            return
        dearest = [f for f in self._who() if f[0].casefold() in DEAREST and now - self.greeted.get(f[0], float("-inf")) >= GREET_AGAIN]
        if dearest and not talking and not self.ears.voice_now():  # even in the middle of a talk with someone else
            self.greet_by, self.unanswered = None, 0
            self._met(now)
            self._follow(15)
            self.say(self._hello(dearest), "hello")
            return
        if now <= self.awake_until or talking:
            self._fidget(people)  # small tilts keep him alive between two sentences
            return
        if self._wonders_who(now):
            self.greet_by = None
            return
        if arrived:
            self.greet_by = now + (FACE_SECONDS if self.faces and self.faces.works else 0.0)
        friends = [f for f in self._who() if now - self.greeted.get(f[0], float("-inf")) >= GREET_AGAIN]
        if friends or (self.greet_by is not None and now >= self.greet_by):
            self.greet_by, self.unanswered = None, 0
            self._met(now)
            self._follow(15)
            if friends:
                self.say(self._hello(friends), "hello")  # someone it knows by name: call them by name
            elif self.faces and self.faces.works and self.faces.unasked():
                self._ask_name(now)  # a new face: call out, invite them to talk
            else:
                self.say(INTRO[self.language], "hello")
        elif people and (question := self._ask_thing(new, now)):  # a new, unnamed thing: ask what it is
            self._follow(AWAKE_SECONDS)
            self.say(question, "hello")
            return
        elif self._wonders(now, bool(people)):
            return
        elif mood.name != SLEEPY and self._misses_owner(now):
            return
        elif people and mood.name != SLEEPY and self.live.now.chatty and (arrived or new or self.shake.moving()) \
                and self.unanswered < UNANSWERED and now >= self.chat_at and now - self.voices_at >= POLITE_SECONDS:
            self._chat(seen)
        else:
            if people and self.tracking() == "always":
                self._follow(4)
            self._fidget(people)

    def _fidget(self, people: list) -> None:
        """A small movement now and then, never while someone speaks, and always with stillness after it."""
        now, live = time.monotonic(), self.live.now
        if not live.idle_motion or not self.may_move() or not self.head.still() or self.ears.voice_now() \
                or not self.idle.due(now, self.mood.name, live.fidget_every):
            return
        busy = now <= self.awake_until or self.follower.following()
        if step(people) is not None and not busy:  # someone is there, but not in the middle: look at them
            self.idle.busy(now)
            self._follow(4)
            return
        try:
            self.idle.play(self.idle.pick(self.mood.name, bool(people) or busy, self.follower.end()), self.head)
        except (OSError, RuntimeError) as exc:
            log.warning("could not turn the head: %s", type(exc).__name__)
        finally:
            self.idle.busy(time.monotonic())  # the stillness counts from the end of the movement

    def _follow(self, seconds: float) -> None:
        """Looks at people for a while, unless it has turned its back on them."""
        self.follower.follow(0 if self.mood.sulking else seconds)

    def touched(self, count: int = 1, ago: float = 0.0) -> None:
        if self.mood.resting:
            return
        if not self.head.still(ago):
            log.info("a knock while the head was turning: ignored")
            return
        if not self.shake.sees():
            log.info("a knock, but there is no picture to check it with: ignored")
            return
        felt, share, shift = self.shake.felt(self.live.now.tap_shift, ago=ago)
        leftover = getattr(self.shake, "last", (0.0, 0.0, 0.0))[2]
        log.info("%d knock(s) %s: the picture moved %.2f, %.1f%% of it changed, %.1f%% left over after aligning",
                 count, "felt" if felt else "ignored", shift, share * 100, leftover * 100)
        if felt:
            self._rung(count)

    def _rung(self, count: int, call: bool | None = None) -> None:
        """Someone pressed the button on its head: it answers like a phone, or complains, see pet.phone."""
        now = time.monotonic()
        self.taps += count
        self.unanswered = 0
        if call is None and count == 1 and not self.mood.sulking:  # one tap is just a tap: an instant ouch, no phone, no ring
            self.mood.enjoyed(now)
            self.follower.halt()
            self._move_while_speaking(self.head.wiggle)
            self.say(random.choice([line for line in OUCH if line != self.last_said] or OUCH))
            self.awake_until = time.monotonic() + AWAKE_SECONDS
            return
        who = self._who()
        name = who[0][0] if len(who) == 1 and not self.faces.strangers() else ""
        reply = self.phone.tapped(count, now, self.mood.name == SLEEPY, self.mood.sulking, name, call)
        log.info("rung %d time(s): %s", count, reply.kind)
        self.events.did("tap", times=count, answer=reply.kind)
        self.follower.halt()
        if reply.kind == "complaint":
            self.mood.annoyed(now, reply.grumpy)
            self._move_while_speaking(lambda: commands.perform("shake", self.head, self.see))
        elif reply.kind == "hang up":
            was = self.mood.sulking
            self.mood.annoyed(now, sulk=True)
            if not was:
                self.turned_away = 1 if self.follower.end() != 1 else -1  # not against the end of its reach
                self._move_while_speaking(lambda: self.head.glide(AWAY[0] * self.turned_away, *AWAY[1:]))
        elif reply.kind in ("answer", "call"):
            self.mood.enjoyed(now)
            self._move_while_speaking(lambda: self.head.glide(*EAR))
        self.brain.remember("(someone pressed the button on your head)", reply.line)
        self.say(reply.line, reply.noise)
        if reply.kind in ("answer", "call"):
            self._move_while_speaking(lambda: self.head.glide(EAR[0], -EAR[1], EAR[2]))
            self._follow(AWAKE_SECONDS)
        elif reply.kind == "voicemail":
            self.awake_until = 0.0  # it sleeps on

    def _dance(self) -> None:
        def steps() -> None:
            for pan, tilt, seconds in DANCE:
                self.head.glide(pan, tilt, seconds, over=0.7)

        self.mood.enjoyed(time.monotonic())
        self.follower.halt()
        self._move_while_speaking(steps)
        self.say(random.choice([line for line in DANCING if line != self.last_said]), "dance")

    def _turn_to_greet(self) -> None:
        """Turns to whoever called it and nods; looks both ways when it sees nobody."""
        people = self.see()["people"]
        if not people:
            for pan, seconds in ((-0.5, 0.35), (0.5, 0.7), (-0.5, 0.35)):
                self.head.glide(pan, 0.0, seconds, over=1.2)
            return
        if (towards := step(people)) is not None:
            self.head.glide(*towards, over=0.9)
        commands.perform("nod", self.head, self.see)

    def _move_while_speaking(self, move) -> None:
        def run() -> None:
            try:
                move()
            except (OSError, RuntimeError) as exc:
                log.warning("could not turn the head: %s", type(exc).__name__)

        if self.may_move():
            threading.Thread(target=run, daemon=True).start()

    def _someone_talking(self) -> bool:
        """Whether that voice in the room is somebody else's, and not the end of its own coming back late."""
        return self.ears.voice_now() and time.monotonic() - self.quiet_since >= self.echo_seconds

    def _since_he_spoke(self, phrase) -> float:
        """Seconds from the end of its own last sound to the beginning of this phrase."""
        long = len(phrase) / RATE if isinstance(phrase, np.ndarray) else 0.0
        return time.monotonic() - long - self.quiet_since

    def heard(self, phrase) -> None:
        since, turning = self._since_he_spoke(phrase), not self.head.still()
        talking = self._talking()
        text = self.transcriber.text(phrase)
        if not text:
            if not talking and not turning and since > 3 and isinstance(phrase, np.ndarray) and np.sqrt(np.mean(phrase ** 2)) >= NOISE:
                self.noise_at = time.monotonic()
            return
        if echo(text, self._own_words() if talking else self.last_said, 0.0 if talking else since, talking):
            log.info("(heard itself, %.1f s after it stopped: %s)", since, text)
            return
        sure = getattr(self.transcriber, "sure", (None, None))
        shouted = self.loudness.shouted(phrase)
        if self.loudness.faint() and not called(text) and (turning or len(text.split()) == 1):
            log.info("(too faint to be sure, %s: %s)", "its head was turning" if turning else "one word", text)
            return
        if talking and self._stopped_by(text):
            self.interrupt()
        elif talking and only_name(text):
            log.info("(it is saying its own name: %s)", text)
            return
        elif talking and sure[0] is not None and sure[0] < BREAK_IN:
            log.info("(not sure enough to listen to it while it talks: %s)", text)
            return
        if self.asking_thing and not called(text) and not wants_quiet(text) and commands.command(text) is None:
            label, self.asking_thing = self.asking_thing, ""  # the answer to "what is this thing?"
            self._said("You", text)
            name = self.things.learn(label, text)
            self.mood.enjoyed(time.monotonic())
            self.unanswered, self.language = 0, "en"
            self._follow(AWAKE_SECONDS)
            self.say(f"Oh! So this {label} is called {name}. I will remember that for life!" if name
                     else "Hmm, I did not catch a name. What is it called?")
            self.awake_until = time.monotonic() + AWAKE_SECONDS
            return
        self.voices_at = self.someone_at = time.monotonic()
        waited = bool(self.unfinished)  # only once, or a noisy room would silence it
        named = called(text) or called(self.unfinished)
        awake = time.monotonic() <= self.awake_until
        if self.mood.resting and not named:
            log.info("(resting, so it stays quiet: %s)", text)  # only its name wakes it again
            return
        voice = self.voices.who(phrase, text) if self.voices else ""
        voice = self._join(voice)
        log.info("%s: %s", voice or "You", text)
        if self.unfinished:
            if UNSURE in (voice, self.unfinished_voice):  # most likely the same person going on
                voice = self.unfinished_voice if voice == UNSURE else voice
            elif voice != self.unfinished_voice:  # somebody else spoke: two turns, not one sentence
                self.brain.remember(self.unfinished, voice=self.unfinished_voice)
                self.unfinished = ""
        if self.unfinished:  # one sentence in two parts is as sure as its worse part
            sure = tuple(None if None in both else how(both) for both, how in zip(zip(self.sure, sure), (min, sum)))
        self.sure = sure
        text, self.unfinished = f"{self.unfinished} {text}".strip(), ""
        if explicit(text):  # a one-month-old does not answer about sex or anything rude; nothing is remembered
            self._said(voice or "You", text)
            self.say("I am only a tiny baby — I do not talk about that!")
            self.awake_until = time.monotonic() + AWAKE_SECONDS
            return
        if self._getting_to_know(text, voice) or ((named or awake) and self._forgetting(text, voice)):
            return
        if (named or awake or self.mood.sulking) and self._feelings(text, shouted, voice):
            return
        # No wake word is needed: whatever is said near it goes to its brain, which answers what is
        # meant for it and passes on what is not. Saying "Bumble Q" makes that certain.
        self._answer(text, named or awake, may_wait=not waited, voice=voice)

    def _feelings(self, text: str, shouted: bool, voice: str = "") -> bool:
        """Cries when it is told off loudly, and cheers up when someone is kind again. False if it was neither."""
        if shouted and scolding(text):
            self._hurt(text, voice)
        elif self.mood.name in (HURT, ANNOYED) and comforting(text):
            self._cheer_up(text, voice)
        else:
            return False
        return True

    def _hurt(self, text: str, voice: str = "") -> None:
        self.cries += 1
        self.mood.scolded(time.monotonic())
        self._feel(text, CRY, "cry", voice)

    def _cheer_up(self, text: str, voice: str = "") -> None:
        rung = self.mood.name == ANNOYED
        self.mood.comforted(time.monotonic())
        self.phone.calmed()
        if self.turned_away:  # it looks at people again
            back, self.turned_away = -self.turned_away, 0
            self._move_while_speaking(lambda: self.head.glide(AWAY[0] * back, *AWAY[1:]))
        self._feel(text, (self.phone.forgiven(),) if rung else COMFORTED, "hello", voice)

    def _feel(self, text: str, lines: tuple[str, ...], noise: str, voice: str) -> None:
        self._said(voice or "You", text)
        self.unanswered = 0
        self.follower.halt()
        if noise == "cry" and self.may_move():
            threading.Thread(target=self.head.wiggle, daemon=True).start()  # shakes its head while it cries
        answer = random.choice([line for line in lines if line != self.last_said] or lines)
        self.brain.remember(text, answer, voice)
        self.say(answer, noise)
        if noise == "cry" and wants_quiet(text):  # "shut up!" is still obeyed
            self.mood.rest(time.monotonic())
            self.awake_until = 0.0
            return
        self.awake_until = time.monotonic() + AWAKE_SECONDS
        self._follow(AWAKE_SECONDS)

    def _answer(self, text: str, named: bool, may_wait: bool, voice: str = "") -> None:
        if named and wants_quiet(text):  # it wakes again when its name is called
            self._said(voice or "You", text)
            self.mood.rest(time.monotonic())
            self._follow(0)
            self.say(BYE["en"], "yawn")
            self.awake_until = 0.0
            return
        if named and only_name(text):
            # Called by name and nothing else: it notices at once, in its own voice, and listens on.
            self._said(voice or "You", text)
            self.mood.enjoyed(time.monotonic())
            self.unanswered, self.language = 0, "en"
            self._follow(AWAKE_SECONDS)
            self.say(random.choice(NOTICE[self.language]))
            self._move_while_speaking(self._turn_to_greet)
            return
        feeling = self.mood.style.feeling  # as it was when it was spoken to
        action = commands.command(text)  # a head turn it was asked for, if any
        if action is None:
            with self._busy("thinking"):
                answer = self._think(text, feeling, named, voice)
            if answer is None:  # it keeps listening until its time is up, but does not join in
                log.info("(not meant for me)")
                self._follow(0)
                return
            if may_wait and self._someone_talking():
                log.info("(they are still talking, so it waits)")
                self.unfinished, self.unfinished_voice, self.held_at = text, voice, time.monotonic()
                self.awake_until = self.held_at + AWAKE_SECONDS
                return
        self._said(voice or "You", text)
        self.mood.enjoyed(time.monotonic())
        self.unanswered, self.language = 0, "en"
        if action is not None:
            answer = self._move(action, text, voice)
        self.say(answer)
        if action is None:
            sure = self.sure
            threading.Thread(target=lambda: self._learn(text, voice, sure), daemon=True).start()  # it can listen meanwhile
        self.mood.enjoyed(time.monotonic())
        self.awake_until = time.monotonic() + AWAKE_SECONDS
        # An asked turn must not be undone by looking back at the person, unless that was the wish.
        self._follow(0 if action not in (None, "me") else AWAKE_SECONDS)

    def _wonders_who(self, now: float) -> bool:
        """Asks somebody new for their name, once a visit, when it is quiet. Whether it did."""
        if not self.faces or not self.faces.works or not self.faces.unasked():
            self.strange_since = None
            return False
        self.strange_since = self.strange_since or now
        if now - self.strange_since < STRANGE_SECONDS or now - self.voices_at < POLITE_SECONDS or self.ears.voice_now():
            return False
        if [f for f in self._who() if now - self.greeted.get(f[0], float("-inf")) >= GREET_AGAIN]:
            return False  # friends first
        self._ask_name(now)
        return True

    def _ask_name(self, now: float) -> None:
        self.strange_since = None
        self.faces.ask_one()
        self._follow(30)  # turns to them
        self.unanswered = 0
        line = random.choice(meet.LINES["ask"])
        self.say(line, "hello")
        self.brain.remember("(a new person is here)", line)
        self.meeting = meet.Meeting(time.monotonic())

    def _getting_to_know(self, text: str, voice: str) -> bool:
        """Takes answers to its own questions about who someone is. False if the words were something else."""
        now = time.monotonic()
        if self.may_voice:
            whose, name, until = self.may_voice
            answer = meet.said_yes(text) if now <= until and voice in (whose, UNSURE) else None
            if now > until or answer is not None:
                self.may_voice = None
            if answer is not None:
                if answer:
                    self._keep_voice(whose, name)
                self._reply(text, random.choice(VOICE_KEPT[answer]).format(name), voice)
                return True
        if self.meeting and self.meeting.over(now):
            self.meeting = None
        if not self.meeting or commands.command(text) or wants_quiet(text):
            return False
        unclear = voice in ("", UNSURE)
        step = self.meeting.hears(text, voice, unclear, now)
        name, whose = self.meeting.name, self.meeting.voice
        if step is None:
            return False
        line, what = step
        if what == "use" and self.voices and whose and not self.voices.named(whose):
            self.voices.name(whose, name)
            self.meeting.voice = name
        self._reply(text, random.choice(meet.LINES[line]).format(name), voice)
        if what in ("keep", "stop"):
            self.meeting = None
        elif self.meeting:  # its question took a while to say
            self.meeting._until = time.monotonic() + meet.WAITS
        if what == "keep":
            threading.Thread(target=lambda: self._keep(whose, name), daemon=True).start()
        return True

    def _forgetting(self, text: str, voice: str) -> bool:
        """Forgets what it was just taught, or a whole person who asks for it and is sure. False for other words."""
        now = time.monotonic()
        if self.may_forget:
            whose, name, until = self.may_forget
            mine = voice == whose or (voice in ("", UNSURE) and [n for n, _ in self._who()] == [name])
            answer = meet.said_yes(text) if now <= until and mine else None
            if now > until or answer is not None:
                self.may_forget = None
            if answer:
                self.forget_person(name)
                self._reply("(someone asked to be forgotten)", GONE, "")
                return True
            if answer is False:
                self._reply(text, NOT_GONE.format(name), voice)
                return True
        if FORGET_ME.search(text):
            here = [n for n, _ in self._who()]
            named = self.voices is not None and voice not in ("", UNSURE) and self.voices.named(voice)
            name = voice if named else here[0] if len(here) == 1 and not self.faces.strangers() and self.people <= 1 else ""
            if not name:
                self._reply(text, WHO_ASKS, voice)
                return True
            self._reply(text, SURE.format(name), voice)
            self.may_forget = (voice, name, time.monotonic() + 30.0)
            return True
        if FORGET_THAT.search(text) and (gone := self.brain.forget_lately()):
            log.info("forgot what it was just told: %d", len(gone))
            self._reply(text, "Okay, it is gone. Poof! What were we talking about?", voice)
            return True
        return False

    def forget_person(self, name: str) -> bool:
        """Removes someone's facts, talks, face and voice. Whether there was anything."""
        bangla = (self.known.find(name) or {}).get("bn", "") if self.known else ""
        gone = [bool(self.brain.forget_person(name))]
        gone.append(bool(self.faces and self.faces.forget(name)))
        gone.append(bool(self.voices and self.voices.forget(name)))
        gone.append(bool(self.known and self.known.forget(name)))
        self.together = {voice: seen for voice, seen in self.together.items() if name not in seen}
        for line in list(self.talk):
            if line["who"] == name:
                self.talk.remove(line)
        self.greeted.pop(name, None)
        self.events.forget_person(name)
        log.info("forgot a person" + (" with a Bangla name too" if bangla and bangla != name else ""))
        return any(gone)

    def _summarise(self) -> None:
        try:
            self.brain.summarise()
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            log.warning("could not sum up the talk, so it tries again later: %s", type(exc).__name__)

    def _present(self, voice: str = "") -> tuple[list[str], bool]:
        """Everyone it is sure is there, by name; and whether the one who talks is there alone."""
        here = [name for name, _ in self._who()]
        if voice and self.voices and voice != UNSURE and self.voices.named(voice) and voice not in here:
            here.append(voice)
        strangers = self.faces.strangers() if self.faces and self.faces.works else 0
        return here, len(here) == 1 and not strangers and self.people <= 1

    def _reply(self, text: str, answer: str, voice: str) -> None:
        self._said(voice or "You", text)
        self.mood.enjoyed(time.monotonic())
        self.unanswered = 0
        self.brain.remember(text, answer, voice)
        self.say(answer)
        self.awake_until = time.monotonic() + AWAKE_SECONDS
        self._follow(AWAKE_SECONDS)

    def _keep(self, voice: str, name: str) -> None:
        """Remembers someone who said yes."""
        if self._face({"name": name, "bangla": ""}, "en") == "known":
            return  # that face has another name already, so this voice may be somebody else's too
        if voice:
            self._keep_voice(voice, name)

    def _keep_voice(self, label: str, name: str) -> None:
        print_ = self.voices.name(label, name, keep=True) if self.voices else None
        if print_ is not None and self.known:
            self.known.keep_voice(name, print_)
            log.info("it remembers the voice of %s", name)

    def _join(self, voice: str) -> str:
        """Gives a nameless voice the name of the face it belongs to, once it is sure: heard several times with that one
        known face alone in view, and never with another."""
        if not self.voices or voice in ("", UNSURE) or self.voices.named(voice) or self.meeting:
            return voice
        who = self._who()
        if len(who) != 1 or self.faces.strangers() or self.people > 1:
            return voice
        seen = self.together.setdefault(voice, {})
        name = who[0][0]
        seen[name] = seen.get(name, 0) + 1
        if len(seen) > 1 or seen[name] < JOINED or self.voices.named(name):
            return voice
        self.voices.name(voice, name)
        log.info("%s is %s", voice, name)
        now = time.monotonic()
        if now - self.voice_asked.get(name, float("-inf")) >= GREET_AGAIN and self.known and name not in self.known.voices():
            self.voice_asked[name] = now
            self.news.put(MAY_VOICE.format(name))
            self.may_voice = (name, name, now + 60.0)
        return name

    def _who(self) -> list[tuple[str, str]]:
        """Whose faces it recognises right now, as (name, name in Bangla script)."""
        return self.faces.who() if self.faces and self.faces.works else []

    def _met(self, now: float) -> None:
        for name, bangla in self._who():
            self.greeted[name] = now
            if self.known:
                self.known.met(name, bangla)

    def _hello(self, friends: list[tuple[str, str]]) -> str:
        names = [bangla if self.language == "bn" else name for name, bangla in friends]
        log.info("recognised: %s", ", ".join(name for name, _ in friends))
        if any(name.casefold() in DEAREST for name, _ in friends):
            return HELLO_DEAREST
        return random.choice(HELLO[self.language]).format((" আর " if self.language == "bn" else " and ").join(names))

    def _faces_note(self) -> str:
        """Whose faces it recognises, in words for the brain."""
        if not self.faces or not self.faces.works:
            return ""
        note = "Faces you recognise now: " + (", ".join(f"{name} ({bangla})" for name, bangla in self._who()) or "none")
        strangers = self.faces.strangers()
        return note + (f"; faces you do not know: {strangers}" if strangers else "")

    def _face(self, wish: dict[str, str], lang: str) -> str:
        """Learns or forgets a face, and tells how it went at the next quiet moment."""
        name = wish.get("forget") or (wish["bangla"] if lang == "bn" and wish["bangla"] else wish["name"])
        if not self.faces or not self.faces.works:
            how, other = "off", ""
        elif "forget" in wish:
            how, other = "forgot" if self.faces.forget(name) else "unknown", ""
        else:
            how = other = self.faces.learn(wish["name"], wish["bangla"])
            if how not in FACE:
                how = "known"
            elif how == "learned":
                self.greeted[wish["name"]] = time.monotonic()  # they have just met
                if self.known:
                    self.known.met(wish["name"], wish["bangla"])
        log.info("face of %s: %s", name, how)
        self.news.put(FACE[how][lang].format(name, other))
        return how

    def _tidy(self) -> None:
        """Cleans up the memory and the event log, a few times a day."""
        try:
            gone, made = self.brain.tidy()
            self.events.tidy()
            if gone or made:
                log.info("cleaned up its memory: %d expired, %d summaries made", gone, made)
        except (OSError, ValueError) as exc:
            log.warning("could not clean up the memory: %s", type(exc).__name__)
        self.tidy_at = time.monotonic() + self.events.rules.tidy_hours * 3600

    def _learn(self, text: str, voice: str = "", sure: tuple[float | None, float | None] = (None, None)) -> None:
        how = {k: v for k, v in zip(("confidence", "seconds"), sure) if v is not None}
        try:
            learned, dropped, face = self.brain.learn(text, voice, **how)
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            log.warning("could not think about what to remember, so it tries again later: %s", type(exc).__name__)
            return
        for fact in learned:
            log.info("learned: %s", fact)
        if dropped:
            log.info("forgot or corrected: %d", dropped)
        if face:
            self._face(face, "en")

    def _move(self, action: str, text: str, voice: str = "") -> str:
        self.follower.halt()  # it must stand still, or the follow would undo the asked turn
        lang = "en"
        try:
            if action == "me" and not self.shake.sees():
                did, kind = "Your eyes are not working, so you could not look for the person.", "blind"
            else:
                if action == "me" and not self.see()["people"]:
                    self.say(SEARCHING[lang])
                did, kind = commands.perform(action, self.head, self.see, self._turn,
                                             self.person_at - self.head.panned)
        except (OSError, RuntimeError) as exc:
            log.warning("could not turn the head: %s", type(exc).__name__)
            did, kind = "You tried to turn your head, but it did not move.", "failed"
        log.info("moved: %s", did)
        self.events.did("move", asked=action, result=kind)
        # Fixed words, chosen after the move really happened: the language model cannot
        # claim a turn that did not happen.
        answer = commands.spoken(kind, lang)
        self.brain.remember(text, answer, voice)
        return answer

    def _turn(self, *how) -> bool | None:
        """Turns the head and checks in the picture that it really moved."""
        before = self.shake.picture()
        self.head.turn(*how)
        return self.shake.turned(before)

    def _sees(self, objects: list[str]) -> list[str]:
        """The things in view, using the names it was told for them, so it can say \"your doll\" instead of \"teddy bear\"."""
        return [f"{o} (called {self.things.named(o)})" if self.things.named(o) else o for o in objects]

    def _ask_thing(self, new: list[str], now: float) -> str:
        """Asks what a new, unnamed thing is called. Like a baby: it asks about everything, and remembers for life."""
        if self.asking_thing:
            return ""
        for label in new:
            if self.things.should_ask(label, now):
                self.asking_thing = label
                self.things.ask(label, now)
                return random.choice(ASK_THING).format(label=label)
        return ""

    def _wonders(self, now: float, someone: bool) -> bool:
        """Asks about a sound it just heard, or about a movement. Whether it did."""
        heard, moved = now - self.noise_at < 4, someone and self.shake.moving()
        if not (heard or moved) or self.mood.name == SLEEPY or not self.live.now.chatty or self.unanswered >= UNANSWERED \
                or now - self.wondered_at < ASK_AGAIN or now - self.voices_at < 5 or self.ears.voice_now():
            return False
        self.wondered_at, self.noise_at = now, float("-inf")
        self.unanswered += 1
        line = random.choice([q for q in (WHAT_SOUND if heard else WHAT_MOVES) if q != self.last_said])
        self.say(line, "hello")
        self.brain.remember("(you heard a sound)" if heard else "(you saw a movement)", line)
        return True

    def _misses_owner(self, now: float) -> bool:
        """After a while without seeing Rabby, it looks and asks for him, then cries for him. True if it said something."""
        owner = (self.known.owner() if self.known else "") or "Rabby"
        if owner.casefold() in {name.casefold() for name, _ in self._who()}:
            self.saw_owner_at, self.missed_at, self.cried_at = now, 0.0, 0.0
            return False
        away = now - self.saw_owner_at
        if away < MISS_SECONDS:
            return False
        if away >= CRY_SECONDS and now - self.cried_at >= CRY_SECONDS:
            self.cried_at = now
            self.mood.scolded(now)  # nobody scolded it; it is just crying for its owner
            self._move_while_speaking(self.head.wiggle)
            self.say(random.choice([line for line in MISSING_CRY if line != self.last_said] or MISSING_CRY), "cry")
            return True
        if now - self.missed_at >= MISS_SECONDS:
            self.missed_at = now
            self._move_while_speaking(lambda: commands.perform("around", self.head, self.see, self._turn))
            self.say(random.choice([line for line in MISSING if line != self.last_said] or MISSING), "hello")
            return True
        return False

    def _think(self, text: str, feeling: str, named: bool, voice: str = "") -> Iterable[str] | None:
        """The answer, once its first sentence is there; None if there is nothing to say."""
        self._follow(120)  # while thinking and speaking; shortened afterwards
        seen = self.see()
        lang = "en"  # it understands Bangla, but it always answers in English
        present, alone = self._present(voice)
        try:
            answer = self.brain.talk(text, self._sees(seen["objects"]), mood=feeling, where=where(seen["people"]),
                                    language=LANGUAGES[lang], named=named, eyes_work=self.shake.sees(), who=self._faces_note(),
                                    voice=voice, present=present, alone=alone)
            self._met(time.monotonic())
            first = next(answer, None)
            return None if first is None else chain([first], answer)
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            code = getattr(exc, "code", None)
            log.warning("DeepSeek did not answer: %s", {401: "the API key was refused", 402: "the account has no credit"}
                        .get(code, code or type(exc).__name__))
            if not named:
                return None
            self.brain.remember(text, SORRY[lang], voice)  # a word played still counts
            return [SORRY[lang]]

    def _plan_chat(self, now: float) -> None:
        self.chat_at = now + self.live.now.chat_every * random.uniform(0.7, 1.4)

    def _chat(self, seen: dict) -> None:
        """Says something by itself, and listens for an answer."""
        self.unanswered += 1
        self._plan_chat(time.monotonic())
        try:
            answer = self.brain.remark(self._sees(seen["objects"]), self.mood.style.feeling, where(seen["people"]), LANGUAGES[self.language],
                                       who=self._faces_note(), present=self._present()[0])
            first = next(answer)
        except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
            log.warning("DeepSeek did not answer: %s", getattr(exc, "code", None) or type(exc).__name__)
            return
        if self.ears.voice_now():
            return
        self._follow(60)
        self.say(chain([first], answer))
        self.awake_until = time.monotonic() + AWAKE_SECONDS
        self._follow(AWAKE_SECONDS)

    def _apply_settings(self) -> None:
        now = self.live.refresh()
        self.mood.sleepy_after, self.mood.happy_for = now.sleepy_after, now.happy_for


def already_running() -> bool:
    """True when another Bumble Q already holds the (Windows) mutex.

    Two pets at once fight over the camera's single speaker channel and both go mute, and the
    desktop launcher's watchdog restarts the pet whenever it finds none — so a second copy must
    bow out quietly instead of starting.
    """
    if os.name != "nt":
        return False
    import ctypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, r"Local\BumbleQPet")  # stays open for the life of the process
    return kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def main() -> int:
    p = argparse.ArgumentParser(description="Bumble Q, the talking robot pet")
    p.add_argument("--api", default="http://localhost:8010", help="dashboard API")
    p.add_argument("--live", default="http://127.0.0.1:8090", help="edge agent's live view, for what it sees")
    p.add_argument("--status-port", type=int, default=8091, help="where a panel can read its mood; 0 turns it off")
    p.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"], help="where to recognise speech")
    args = p.parse_args()
    if already_running():
        print("Bumble Q is already awake in another window; closing this one.")
        return 0
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "faster_whisper"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    keys = config.load()
    if any(not keys.get(field) for field in config.FIELDS):
        p.error("run `python -m pet.config` first to save your keys")
    camera = next((c for c in Uplink(args.api, keys["RV_DEVICE_TOKEN"]).fetch_config().cameras
                   if c.source and c.source.startswith("rtsp://")), None)
    if camera is None:
        p.error("the dashboard has no camera with an RTSP address")

    head, shared = Head(camera.source), Shared()
    see = lambda: look(args.live, camera.id)
    log.info("waking up...")
    transcriber = Transcriber(args.device)
    shake = Shake(args.live, camera.id, lambda: head.still() and not shared.disturbed(camera.id))  # tells a real touch from a clap or a voice
    known = faces.Faces(shake.photo, faces.Eyes() if faces.ready() else None)
    if known.works:
        known.watch()
    else:
        log.info("it cannot recognise faces: run `python -m pet.faces` once")
    people = People()
    for name, bangla in known.known():  # faces it learned before it kept records of people
        if people.find(name) is None:
            people.met(name, bangla)
    voices, limits = Voices(known=people.voices()), rules.load()
    memory = Memory(names=lambda: [(p["name"], p.get("bn", "")) for p in people.all()], owner=people.owner, labels=voices.labels, rules=limits)
    events = Events(EVENTS, lambda: shared.private(camera.id), limits)
    pet = Pet(head=head, people=people, speaker=Speaker(camera.source), brain=Brain(keys["DEEPSEEK_API_KEY"], memory=memory, talks=Talks(TALKS)),
              ears=Ears(camera.source, lambda: shared.private(camera.id), keys.get("PET_MIC", "")), transcriber=transcriber,
              follower=Follower(head, see, shake.picture,
                                lambda: shared.may_move(camera.id) and shared.tracking(camera.id) != "off"),
              may_move=lambda: shared.may_move(camera.id), tracking=lambda: shared.tracking(camera.id),
              shake=shake, see=see, live=settings.Live(), faces=known, voices=voices, events=events)
    # The fixed lines for a tap and for waking up are synthesised once, in the background, so they
    # can be said the very moment they are needed instead of waiting for the voice service.
    threading.Thread(target=voice.preload, args=((HELLO_DEAREST,) + WHAT_SOUND + WHAT_MOVES + NOTICE["en"] + OUCH + phone.EVERY,), daemon=True).start()
    threading.Thread(target=pet.salat.refresh, daemon=True).start()  # today's prayer times, for the reminders
    if args.status_port:
        panel = Panel(pet, camera.id, Guard(args.api), lambda: shared.private(camera.id))
        status.serve(pet.state, args.status_port, panel)
    if shared.may_move(camera.id):
        head.wiggle()
    log.info('awake: say "Bumble Q" to talk')
    pet.run()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Bumble Q is asleep.")
