"""What Bumble Q's own page on the dashboard shows and may ask of it.

Unlike /state.json this holds what was said and remembered, so every call needs a signed-in visitor
who may use its camera, and changing anything needs the owner.
"""
from __future__ import annotations

import time
from collections.abc import Callable

from agent.control import Guard, Refused

from . import settings
from .lines import Lines
from .memory import _live as memory_live

LONGEST = 300  # letters
WAITING = 3  # orders that may wait at once
ORDERS = {"scold", "sorry", "tickle", "sleep", "wake", "ring", "dance"}  # these need no words


class Panel:
    def __init__(self, pet, camera_id: str, guard: Guard, private: Callable[[], bool] = lambda: False,
                 lines: Lines | None = None) -> None:
        self.lines = lines or Lines()
        self._pet, self._camera, self._guard, self._private = pet, camera_id, guard, private

    def check(self, cookie: str | None, write: bool) -> None:
        self._guard.check(cookie, self._camera, write)

    def state(self) -> dict:
        pet, now = self._pet, time.monotonic()
        private = self._private()
        faces = pet.faces if pet.faces and pet.faces.works else None
        doing = pet.doing or ("resting" if pet.mood.resting else "listening" if now < pet.awake_until else "watching")
        return {
            **pet.state(), "camera": self._camera, "private": private, "doing": doing,
            "saying": pet.last_said if doing == "speaking" else "",
            "sees": [] if private else pet.see()["objects"],
            "awake_seconds": round(now - pet.born), "replies": pet.replies, "cries": pet.cries, "taps": pet.taps,
            "talk": [{**line, "at": round(now - line["at"])} for line in list(pet.talk)],
            "moods": [{"mood": mood, "ago": round(now - since)} for since, mood in list(pet.moods)],
            "memories": [_shown(f) for f in pet.brain.memory.facts()],
            "review": _review(pet.brain.memory.everything()),
            "faces": [{"name": name, "bangla": bangla} for name, bangla in faces.known()] if faces else [],
            "here": [name for name, _ in faces.who()] if faces and not private else [],
            "limits": settings.LIMITS,
            "known": self._people(faces), "summaries": pet.brain.talks.all(), "lines": self.lines.all(),
        }

    def face(self) -> tuple[str, str]:
        """What he is doing and how he feels, light enough to ask many times a second."""
        pet = self._pet
        doing = pet.doing or ("resting" if pet.mood.resting else "listening" if time.monotonic() < pet.awake_until else "watching")
        return doing, pet.mood.name

    def _people(self, faces) -> list[dict]:
        """Everyone it knows by name, and which of its memories are about them."""
        pet = self._pet
        people = {p["name"]: {**p, "face": False} for p in pet.known.all()} if pet.known else {}
        for name, bangla in faces.known() if faces else []:
            people.setdefault(name, {"name": name, "bn": bangla, "first": "", "last": "", "voice": False})["face"] = True
        memory = pet.brain.memory
        facts = memory.facts()
        about = memory._people(facts)
        for person in people.values():
            person["facts"] = [f["fact"] for f in facts if memory._whose(f, about).casefold() == person["name"].casefold()]
        return list(people.values())

    def do(self, what: str, given: dict) -> None:
        """Raises Refused with a reason its owner can read."""
        from .main import MOVES  # main also starts this panel

        pet = self._pet
        if what == "settings":
            try:
                settings.save(given)
            except ValueError:
                raise Refused(422, "That setting is not possible.") from None
        elif what == "keep-line":
            if not self.lines.keep(_words(given)):
                raise Refused(409, "I have that one already, or my list is full.")
        elif what == "drop-line":
            if not self.lines.drop(_words(given)):
                raise Refused(404, "That one is gone already.")
        elif what == "teach":
            if not pet.brain.correct(learn=_words(given)):
                raise Refused(409, "I already know that.")
        elif what == "forget":
            if not pet.brain.correct(forget=_words(given, longest=1000)):
                raise Refused(404, "I do not remember that any more.")
        elif what == "correct":
            if not pet.brain.memory.edit(_words(given, longest=1000), _words({"text": given.get("to")})):
                raise Refused(409, "I could not change that. Maybe I know it already.")
        elif what == "review":
            if not pet.brain.decide(_words(given), str(given.get("how"))):
                raise Refused(409, "That has changed already. Look again.")
        elif what == "owner":
            if not pet.known or not pet.known.choose_owner(_words(given)):
                raise Refused(404, "I do not know anyone by that name.")
        elif what == "forget-person":
            if not pet.forget_person(_words(given)):
                raise Refused(404, "I do not know anyone by that name.")
        elif what == "forget-face":
            if not pet.faces or not pet.faces.forget(_words(given)):
                raise Refused(404, "I do not know that face.")
        elif what in ORDERS or what in ("say", "ask", "move", "tap"):
            words = "" if what in ORDERS else _words(given)
            if what == "tap" and words not in ("1", "2", "3"):
                raise Refused(422, "Tap me one, two or three times.")
            if what == "move":
                if words not in MOVES:
                    raise Refused(422, "I do not know that move.")
                if self._private():
                    raise Refused(409, "Privacy mode is on, so my head stays still.")
            if pet.orders.qsize() >= WAITING:
                raise Refused(429, "One thing at a time! I am still busy.")
            pet.orders.put((what, words))
        else:
            raise Refused(404, "I do not know how to do that.")


def _shown(fact: dict) -> dict:
    """A memory for the page, without the words as they were heard."""
    return {k: v for k, v in fact.items() if k not in ("audit_payload", "source_ids")}


def _review(facts: list[dict]) -> dict:
    """What its owner should decide about, and what was replaced or merged and can come back."""
    by_id = {f["id"]: f for f in facts if f.get("id")}
    pairs = {tuple(sorted((f["id"], other))) for f in facts if memory_live(f) for other in f.get("conflicts_with", []) if other in by_id}
    gone = [f for f in facts if f.get("status") in ("superseded", "merged")]
    return {"conflicts": [[_shown(by_id[one]), _shown(by_id[other])] for one, other in sorted(pairs)],
            "quarantined": [_shown(f) for f in facts if f.get("status") == "quarantined"],
            "replaced": [{**_shown(f), "by": by_id.get(f.get("superseded_by_id") or f.get("merged_into_id"), {}).get("fact", "")} for f in gone]}


def _words(given: dict, longest: int = LONGEST) -> str:
    words = given.get("text")
    if not isinstance(words, str) or not words.strip():
        raise Refused(422, "Write something first.")
    if len(words) > longest:
        raise Refused(422, f"That is too long for me. Use at most {longest} letters.")
    return words if longest > LONGEST else " ".join(words.split())
