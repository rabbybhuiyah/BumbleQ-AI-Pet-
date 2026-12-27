"""Bumble Q's movements: it really turns its head when the person asks it to look somewhere.

The words are understood here, not by the language model, so "turn left" always moves
the head. What really happened is then told to the brain (see brain.Brain.reply), so its
answer about it is true.
"""
from __future__ import annotations

import re

from .follow import SPEED, step

TURN_SECONDS = 0.6  # left / right: about a third of the picture's width at SPEED
TILT_SECONDS = 0.7  # up / down: about a fifth of its height
AROUND_SECONDS = 1.6  # a long sweep to look behind it

_EN_VERB = re.compile(r"\b(?:turn|look|face|point|move|nod|shake)\b", re.I)
_BN_VERB = re.compile(r"তাকাও|তাকান|তাকিয়ে|ঘোরাও|ঘোরান|ঘোরো|ঘুরো|ঘুরাও|দেখাও|দেখান")

_MOVES: dict[str, tuple[float, float, float, str]] = {
    "left": (-SPEED, 0.0, TURN_SECONDS, "You just turned your head to the left."),
    "right": (SPEED, 0.0, TURN_SECONDS, "You just turned your head to the right."),
    "up": (0.0, SPEED, TILT_SECONDS, "You just tilted your head up."),
    "down": (0.0, -SPEED, TILT_SECONDS, "You just tilted your head down."),
    "around": (SPEED, 0.0, AROUND_SECONDS, "You just turned your head around to look behind you."),
}


def _en(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


def command(text: str) -> str | None:
    """Which head movement a sentence asks for: left, right, up, down, around, nod, shake or me."""
    text = text.strip()
    if not text:
        return None
    bn = bool(_BN_VERB.search(text))
    if not (_EN_VERB.search(text) or bn):
        return None
    if _en(r"\b(?:look|turn|face|point)\b[^.?!]{0,24}\b(?:at|towards?|to)\s+me\b|\bthis way\b|\bmy way\b", text) \
            or (bn and ("আমার দিকে" in text or "এদিকে" in text)):
        return "me"
    if _en(r"\bnod\b", text):
        return "nod"
    if _en(r"\bshake\s+(?:your\s+)?head\b|\bhead\s+shake\b", text):
        return "shake"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\b(?:up|upwards?|sky|above|ceiling)\b", text) \
            or (bn and ("উপর" in text or "আকাশ" in text)):
        return "up"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\b(?:down|downwards?|floor|below|ground)\b", text) \
            or (bn and ("নিচ" in text or "মেঝে" in text)):
        return "down"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\bleft\b", text) \
            or (bn and ("বাঁ" in text or "বাম" in text)):
        return "left"
    if _en(r"\b(?:look|turn|point|face)[^.?!]{0,20}\bright\b", text) \
            or (bn and "ডান" in text):
        return "right"
    if _en(r"\b(?:turn|look|spin|go)\b[^.?!]{0,20}\b(?:around|behind(?:\s+you)?|backwards?)\b", text) \
            or (bn and ("পেছনে" in text or "পিছনে" in text or "ঘুরে" in text or "ঘুরো" in text)) \
            or _en(r"\bturn\s+(?:your\s+)?(?:head|camera|face)\b", text) \
            or (bn and "মাথা" in text and ("ঘোরাও" in text or "ঘুরাও" in text or "ঘোরো" in text)):
        return "around"
    if _en(r"\bmove\s+(?:your\s+)?head\b", text):
        return "around"  # "move your head" without a direction: show a turn
    return None


def perform(what: str, head, people: list) -> str:
    """Does the movement now; returns a true note for the brain about what happened."""
    if what == "me":
        if not people:
            return "You looked for the person but you cannot see anyone in view."
        turn = step(people)
        if turn is None:
            return "You are already looking straight at the person."
        head.turn(*turn)
        return "You just turned your head to look at the person."
    if what == "nod":
        head.turn(0.0, -SPEED, 0.3)
        head.turn(0.0, SPEED, 0.3)
        return "You just nodded your head."
    if what == "shake":
        for _ in range(2):
            head.turn(-SPEED, 0.0, 0.3)
            head.turn(SPEED, 0.0, 0.3)
        return "You just shook your head from side to side."
    pan, tilt, seconds, note = _MOVES[what]
    head.turn(pan, tilt, seconds)
    return note
