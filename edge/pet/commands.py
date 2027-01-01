"""Bumble Q's movements: it really turns its head when the person asks it to look somewhere.

The words are understood here, not by the language model, so "turn left" always moves
the head — and the sentence spoken after a move is fixed here too (see SPOKEN), so it
can never claim to have turned when it did not.
"""
from __future__ import annotations

import re
import time

from .follow import SETTLE_SECONDS, SPEED, step

TURN_SECONDS = 0.6  # left / right: about a third of the picture's width at SPEED
TILT_SECONDS = 0.7  # up / down: about a fifth of its height
AROUND_SECONDS = 1.6  # a long sweep to look behind it
SEARCH_SECONDS = 0.9  # one step of looking for someone: a bit over half the picture's width
SEARCH_STEPS = 14  # to one side at most; its whole reach is about this wide
# The Bangla recogniser always loses the short word "বাঁ" (left) but keeps every other
# direction, so "দিকে তাকাও" with no direction before it means left.
_LOST_LEFT = re.compile(r"^(?:.*(?:কিউ|কি|খি|খে|বি|q|bee)\W+)?দিকে\s", re.I)

_EN_VERB = re.compile(r"\b(?:turn(?:ed|s|ing)?|look(?:ed|ing|s)?|face|point(?:ed|ing)?|move(?:d|s|ing)?|nod(?:ded|ding)?|shake|find)\b", re.I)
_BN_VERB = re.compile(r"তাকাও|তাকান|তাকিয়ে|ঘোরাও|ঘোরান|ঘোরো|ঘুরো|ঘুরাও|দেখাও|দেখান|টার্ন")
_BARE = re.compile(r"^\W*(?:in\s+)?to\s+the\s+(left|right|up|down)\b", re.I)  # "In to the left" = turn to the left

_MOVES: dict[str, tuple[float, float, float]] = {
    "left": (-SPEED, 0.0, TURN_SECONDS),
    "right": (SPEED, 0.0, TURN_SECONDS),
    "up": (0.0, SPEED, TILT_SECONDS),
    "down": (0.0, -SPEED, TILT_SECONDS),
    "around": (SPEED, 0.0, AROUND_SECONDS),
    "around the other way": (-SPEED, 0.0, AROUND_SECONDS),
}

_NOTES = {
    "left": "You just turned your head to the left.",
    "right": "You just turned your head to the right.",
    "up": "You just tilted your head up.",
    "down": "You just tilted your head down.",
    "around": "You just turned your head around to look behind you.",
}

LIMIT = "You tried to turn your head, but it did not move: it seems to be as far as it goes that way.", "limit"

# What Bumble Q says after a move. Fixed here, so every sentence is true by construction.
SPOKEN: dict[str, dict[str, str]] = {
    "en": {
        "left": "Okay, I turned my head to the left!",
        "right": "Okay, I turned my head to the right!",
        "up": "Okay, I am looking up!",
        "down": "Okay, I am looking down!",
        "around": "Okay, I had a good look around!",
        "me": "Here I am, looking straight at you!",
        "centred": "I am already looking at you!",
        "unseen": "I looked everywhere I can, but I cannot find anyone!",
        "blind": "My eyes are not working right now, so I cannot look for you.",
        "nod": "Nodding my head!",
        "shake": "Shaking my head from side to side!",
        "failed": "I tried to turn my head, but it did not move.",
        "limit": "My head did not move, I think it cannot go further that way!",
        "unsure": "I tried to turn, but my eyes are off, so I cannot tell if I moved.",
    },
    "bn": {
        "left": "আচ্ছা, বাঁ দিকে তাকালাম!",
        "right": "আচ্ছা, ডান দিকে তাকালাম!",
        "up": "আচ্ছা, উপরে তাকালাম!",
        "down": "আচ্ছা, নিচে তাকালাম!",
        "around": "আচ্ছা, চারদিকে দেখে নিলাম!",
        "me": "এই যে, তোমার দিকেই তাকালাম!",
        "centred": "আমি তো তোমার দিকেই তাকিয়ে আছি!",
        "unseen": "এদিক ওদিক খুঁজলাম, কিন্তু কাউকে তো পেলাম না!",
        "blind": "আমার চোখ এখন কাজ করছে না, তাই তোমাকে খুঁজতে পারছি না।",
        "nod": "মাথা নাড়লাম!",
        "shake": "মাথা ঝাঁকালাম!",
        "failed": "ঘোরানোর চেষ্টা করলাম, কিন্তু মাথা ঘুরল না।",
        "limit": "মাথা ঘুরল না, মনে হয় ওদিকে আর যায় না!",
        "unsure": "ঘোরার চেষ্টা করলাম, কিন্তু চোখ বন্ধ, তাই ঘুরেছি কি না বুঝতে পারছি না।",
    },
}


def spoken(kind: str, lang: str) -> str:
    """The sentence said after a movement: always true, since the movement was just done here."""
    return SPOKEN.get(lang, SPOKEN["en"]).get(kind, SPOKEN["en"]["failed"])


def _en(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


def command(text: str) -> str | None:
    """Which head movement a sentence asks for: left, right, up, down, around, nod, shake or me."""
    text = re.sub(r"\btry\s+(turn|look|point)ing\b", r"\1", text.strip(), flags=re.I)
    if not text:
        return None
    bare = _BARE.match(text)
    if bare:  # "In to the left": the speech recogniser often drops the verb
        return bare.group(1).lower()
    bn = bool(_BN_VERB.search(text))
    if not (_EN_VERB.search(text) or bn):
        return None
    if _en(r"\b(?:look|turn|face|point)\b[^.?!]{0,24}\b(?:at|towards?|to|for)\s+(?:me|him|her|us|them)\b|\bturn\s+back\s+to\s+me\b|\bfind\s+(?:me|him|her)\b|\bthis way\b|\bmy way\b", text) \
            or (bn and ("আমার দিকে" in text or "এদিকে" in text)):
        return "me"
    if _en(r"\bnod\b", text):
        return "nod"
    if _en(r"\bshake\s+(?:your\s+)?head\b|\bhead\s+shake\b", text):
        return "shake"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\b(?:up|upwards?|top|sky|above|ceiling)\b", text) \
            or (bn and ("উপর" in text or "আকাশ" in text or _en(r"(?:^|\s)আপ(?:\s|[।.!?]|$)", text))):
        return "up"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\b(?:down|downwards?|bottom|floor|below|ground)\b", text) \
            or (bn and ("নিচ" in text or "মেঝে" in text or _en(r"(?:^|\s)ডাউন(?:\s|[।.!?]|$)", text))):
        return "down"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\bleft\b", text) \
            or (bn and ("বাঁ" in text or "বাম" in text or "লেফট" in text or "লেফ্ট" in text
                        or _LOST_LEFT.search(text) is not None)):
        return "left"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\bright\b", text) \
            or (bn and ("ডান" in text or "দান দিক" in text or "রাইট" in text)):
        return "right"
    if _en(r"\b(?:turn|look|spin|go)\b[^.?!]{0,20}\b(?:around|behind(?:\s+you)?|backwards?)\b", text) \
            or (bn and ("পেছনে" in text or "পিছনে" in text or "ঘুরে" in text or "ঘুরো" in text)) \
            or _en(r"\bturn\s+(?:your\s+)?(?:head|camera|face)\b", text) \
            or (bn and "মাথা" in text and ("ঘোরাও" in text or "ঘুরাও" in text or "ঘোরো" in text)):
        return "around"
    if _en(r"\bmove\s+(?:your\s+)?head\b", text):
        return "around"  # "move your head" without a direction: show a turn
    return None


def _search(turn, see, first: float) -> list:
    """Looks to one side and then the other until someone is in view; back to the start if nobody is."""
    for direction in (first, -first):
        steps = 0
        for _ in range(SEARCH_STEPS):
            if not turn(direction, 0.0, SEARCH_SECONDS):  # as far as it goes
                break
            steps += 1
            time.sleep(SETTLE_SECONDS)
            people = see()["people"]
            if people:
                return people
        if steps:
            turn(-direction, 0.0, steps * SEARCH_SECONDS)
    return []


def perform(what: str, head, see, turn=None, last_seen: float = 0.0) -> tuple[str, str]:
    """Does the movement now. Returns (a note about what happened, the kind of movement it was).

    turn moves the head and tells whether it really moved: True, False, or None when nobody can tell.
    The camera itself accepts every turn, even at the end of its reach.
    last_seen says on which side someone was last seen: negative is left.
    """
    turn = turn or (lambda *how: head.turn(*how) or True)
    if what == "me":
        people = see()["people"]
        searched = not people
        if searched:
            people = _search(turn, see, -SPEED if last_seen < 0 else SPEED)
        if not people:
            return "You looked left and right for the person but could not find anyone.", "unseen"
        towards = step(people)
        if towards is None and searched:
            return "You looked around and found the person.", "me"
        if towards is None:
            return "You are already looking straight at the person.", "centred"
        if turn(*towards) is False:
            return LIMIT
        return "You just turned your head to look at the person.", "me"
    if what == "nod":
        head.glide(0.0, -SPEED, 0.3, over=0.7)
        head.glide(0.0, SPEED, 0.3, over=0.7)
        return "You just nodded your head.", "nod"
    if what == "shake":
        for _ in range(2):
            head.glide(-SPEED, 0.0, 0.3, over=0.6)
            head.glide(SPEED, 0.0, 0.3, over=0.6)
        return "You just shook your head from side to side.", "shake"
    went = turn(*_MOVES[what])
    if went is False and what == "around":
        went = turn(*_MOVES["around the other way"])
    if went is None:
        return "You tried to turn your head, but your eyes are off, so you cannot tell whether it moved.", "unsure"
    if not went:
        return LIMIT
    return _NOTES[what], what
