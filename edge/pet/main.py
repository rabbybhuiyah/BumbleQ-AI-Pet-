"""Bumble Q, the talking robot pet.

    python -m pet.config    once, to save your keys
    python -m pet.main      then say "Bumble Q" near the camera

Speech and voices are recognised on this computer. After its wake word is heard, the words, a
label for the voice ("Voice 2, Claude") and the names of what it sees go to DeepSeek, and its
replies go to Microsoft's voice service.
"""
from __future__ import annotations

import argparse
import logging
import random
import time
import urllib.error

from agent.uplink import Uplink

from . import commands, config, voice
from .brain import Brain
from .camera import Head, Speaker
from .ears import TAP, Ears, Transcriber, called, echo, wants_quiet
from .follow import Follower, Presence, look
from .shake import Shake
from .speakers import Voices

log = logging.getLogger("pet")
AWAKE_SECONDS = 15.0  # after a reply, how long it keeps listening without its name
ECHO_SECONDS = 0.5  # what the late microphone still brings back after this is caught by echo()
INTRO = "Buzz buzz, Bumble Q is here! I am your little robot pet. Say Bumble Q when you want to talk to me."
BYE = {"en": "Okay, nap time!", "bn": "আচ্ছা, আমি চুপ করলাম!"}
OUCH = ("আহ, ব্যথা লাগছে!", "এই, আমার মাথায় টোকা দিলে কে?", "হি হি, সুড়সুড়ি লাগছে!", "উফ! আস্তে, আমি তো ছোট্ট!",
        "আরে আরে, মাথাটা ঘুরছে!")
SORRY = "Oops, my brain got a little fuzzy. Can you say that again?"


def main() -> int:
    p = argparse.ArgumentParser(description="Bumble Q, the talking robot pet")
    p.add_argument("--api", default="http://localhost:8010", help="dashboard API")
    p.add_argument("--live", default="http://127.0.0.1:8090", help="edge agent's live view, for what it sees")
    p.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"], help="where to recognise speech")
    args = p.parse_args()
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

    head, speaker, brain = Head(camera.source), Speaker(camera.source), Brain(keys["DEEPSEEK_API_KEY"])
    see = lambda: look(args.live, camera.id)
    follower = Follower(head, see)
    shake = Shake(args.live, camera.id)  # tells a real touch from a clap or a voice
    log.info("waking up...")
    transcriber, voices = Transcriber(args.device), Voices()
    ears = Ears(camera.source)

    last_said = ""

    def say(text: str) -> None:
        nonlocal last_said
        last_said = text
        log.info("Bumble Q: %s", text)
        ears.mute(3600)
        try:
            speaker.play(voice.pieces(text))
        except Exception as exc:  # a lost voice service or camera must not end the pet
            log.warning("could not speak: %s", type(exc).__name__)
        finally:
            ears.mute(ECHO_SECONDS)

    head.wiggle()
    log.info('awake: say "Bumble Q" to talk')
    presence, awake_until = Presence(), 0.0
    asleep = False  # told to be quiet: nothing but its name wakes it
    for phrase in ears.phrases():
        if phrase is None:
            arrived = presence.arrived(bool(see()["people"]), time.monotonic())
            if arrived and not asleep and time.monotonic() > awake_until:
                follower.follow(15)
                say(INTRO)
            continue
        if phrase is TAP:
            if not asleep and shake.felt():
                say(random.choice([line for line in OUCH if line != last_said]))
            elif not asleep:
                log.info("a knock, but the picture did not move: ignored")
            continue
        text = transcriber.text(phrase)
        if not text:
            continue
        if echo(text, last_said):
            log.info("(heard itself)")
            continue
        if time.monotonic() > awake_until and not called(text):
            log.info("(not for me: %s)", text)  # what it heard when nobody called it
            continue
        who = voices.who(phrase, text)  # only of what is said to it, never of other talk in the room
        log.info("%s: %s", who, text)
        if wants_quiet(text):  # it wakes again at "Bumble Q"
            say(BYE[voice.language(text)])
            awake_until, asleep = 0.0, True
            follower.follow(0)
            continue
        asleep = False
        action = commands.command(text)  # a head turn it was asked for, if any
        if action is not None:
            follower.halt()  # it must stand still, or the follow would undo the asked turn
            try:
                did, kind = commands.perform(action, head, see()["people"])
            except (OSError, RuntimeError) as exc:
                log.warning("could not turn the head: %s", type(exc).__name__)
                did, kind = "You tried to turn your head, but it did not move.", "failed"
            log.info("moved: %s", did)
            # Fixed words, chosen after the move really happened: the language model cannot
            # claim a turn that did not happen.
            answer = commands.spoken(kind, voice.language(text))
            brain.remember(text, answer, who)
        else:
            follower.follow(120)  # while thinking and speaking; shortened below
            try:
                answer = brain.reply(text, see()["objects"], who=who)
            except (urllib.error.URLError, OSError, KeyError, ValueError) as exc:
                code = getattr(exc, "code", None)
                log.warning("DeepSeek did not answer: %s", {401: "the API key was refused", 402: "the account has no credit"}
                            .get(code, code or type(exc).__name__))
                answer = SORRY
                brain.remember(text, answer, who)  # the word played still counts
        say(answer)
        awake_until = time.monotonic() + AWAKE_SECONDS
        follower.follow(0 if action is not None else AWAKE_SECONDS)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Bumble Q is asleep.")
