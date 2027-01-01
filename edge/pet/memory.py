"""What Bumble Q was taught. It stays in files on this computer, so it survives a restart.

A fact belongs to a person or to the home. Only the facts that fit the moment are sent along with a talk, see select().
Summaries of past talks, and the last talk itself, are in Talks. What may be kept, and for how long, is decided by pet.rules.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from . import rules as gate
from .rules import Heard, Likeness, Rules

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-memory.json"
TALKS = FILE.with_name("pet-talks.json")
MOST = 500  # facts; then old ones that were never used go
LONGEST = 300  # letters in one fact
KINDS = ("like", "dislike", "family", "birthday", "date", "plan", "place", "joke", "promise", "name", "rule")
KEPT = ("name", "birthday", "family")  # these never go to make room

RULES, ABOUT, FITTING, AT_LEAST, SEARCHED = 10, 15, 12, 8, 30  # facts sent along, by why they are sent
RECALL = re.compile(r"\bremember\b|\bdo you know\b|\bdid i (?:tell|say)\b|\bwhat did (?:i|we)\b|\bi told you\b"
                    r"|মনে আছে|মনে পড়ে|মনে পড়ে|বলেছিলাম|বলছিলাম|জানো", re.I)
ABOUT_ME = re.compile(r"\bknow about me\b|\bremember about me\b|\bwho am i\b|আমার (?:সম্পর্কে|ব্যাপারে) (?:কী|কি)|আমি কে", re.I)
_RULE = re.compile(r"\balways\b|\bnever\b|\bmust\b|\bshould (?:call|be called|say)\b|\bdo not\b|\bcall (?:him|her|them)\b", re.I)
_LASTING = re.compile(r"\bbirthday\b|\bborn\b|\b(?:is|are) (?:called|named)\b|\bname\b|\b(?:wife|husband|mother|father|son|daughter|brother|sister)\b", re.I)
_SECRET = re.compile(r"\b(?:pass(?:word|code|phrase)|pin(?: code| number)?|otp|cvv|cvc)\b|পাসওয়ার্ড|পিন (?:কোড|নম্বর)|(?:\d[ -]?){13,19}", re.I)
_MONTHS = {m: n for n, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_FILLER = set("""a an the is are was were be been of to in on at for and or but with by from as that this it its his her their my your our i you he she
 they we me him them do does did have has had not no yes so very really just about what who when where why how which can could will would like
 please tell know remember bumble q since always never""".split())
# The facts are in English while people often ask in Bangla, so common topics are looked up both ways.
_TOPICS = {"জন্মদিন": "birthday", "জন্ম": "birthday", "নাম": "name", "বন্ধু": "friend", "বউ": "wife", "স্ত্রী": "wife", "ভাবি": "wife", "স্বামী": "husband",
           "মা": "mother", "আম্মু": "mother", "বাবা": "father", "আব্বু": "father", "ভাই": "brother", "বোন": "sister", "ছেলে": "son", "মেয়ে": "daughter",
           "খাবার": "food", "খেতে": "eat", "রং": "color", "রঙ": "color", "গান": "song", "খেলা": "game", "কাজ": "work", "অফিস": "office",
           "বাসা": "home", "বাড়ি": "home", "স্কুল": "school", "পরীক্ষা": "exam", "বিড়াল": "cat", "কুকুর": "dog", "চা": "tea", "কফি": "coffee",
           "পছন্দ": "likes", "ভালোবাসে": "loves", "শহর": "city", "ডাক্তার": "doctor", "ফোন": "phone", "বই": "book", "গাড়ি": "car", "ট্রেন": "train"}


def _tokens(text: str) -> set[str]:
    out = set()
    for word in re.findall(r"[a-z0-9]+|[\u0980-\u09ff]+", text.lower().replace("'s", "")):
        if "\u0980" <= word[0]:
            topic = next((en for bn, en in _TOPICS.items() if word == bn or (len(bn) > 2 and word.startswith(bn))), None)
            out.add(word)
            word = topic
        if word and word not in _FILLER:
            out.add(word[:-1] if len(word) > 3 and word.endswith("s") else word)
    return out


def _same(fact: str) -> str:
    """The fact without what does not change its meaning, to notice doubles. The order of the words stays."""
    return " ".join(w for w in re.findall(r"[^\W_](?:[^\W_]|[\u0980-\u09ff])*", fact.casefold())
                    if w not in ("a", "an", "the", "is", "are", "that", "very", "really", "s"))


def day_in(fact: dict) -> str:
    """The day a fact is about: "2027-01-04", or "05-12" for one that comes back every year. Empty without one."""
    on = fact.get("on")
    if isinstance(on, str) and re.fullmatch(r"(?:\d{4}-)?\d\d-\d\d", on):
        return on
    if not re.search(r"\bbirthday\b|\bborn\b", fact["fact"], re.I):
        return ""
    found = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]{3})[a-z]*\b|\b([a-z]{3})[a-z]* (\d{1,2})(?:st|nd|rd|th)?\b", fact["fact"].lower())
    if not found:
        return ""
    day, month = (found[1], found[2]) if found[1] else (found[4], found[3])
    return f"{_MONTHS[month]:02d}-{int(day):02d}" if month in _MONTHS and 1 <= int(day) <= 31 else ""


class Memory:
    """Read from the file every time, so facts can be corrected or deleted there by hand.

    Each fact is {"fact", "since"} and, when known, "who" (a person's name; none means the home), "kind" (see KINDS), "on" (a day),
    "private" (only for that person's ears), "words" (to find it by), "used" (last needed) and "asked" (already brought up).
    Facts from before people had records have only the first two; whose() finds out about them.

    Newer ones also have "id", "status" (active, quarantined, superseded or merged; none means active), "tier" ("session" for what was
    said once in a chat, else "long_term"), "confidence_score", "verified", "pinned", "hit_count", "created_at", "last_seen_at", "expires_at",
    "canonical_key" (entity.slot, or the hash of what it says), "source_ids", "audit_payload" (the words as heard), "conflicts_with" (ids),
    and "superseded_by_id" or "merged_into_id", which lead to the fact that took its place.
    """

    def __init__(self, file: Path = FILE, names: Callable[[], list[tuple[str, str]]] = lambda: [],
                 owner: Callable[[], str] = lambda: "", labels: Callable[[], dict[str, str]] = lambda: {},
                 rules: Rules | None = None, likeness: Likeness | None = None) -> None:
        self._file, self._names = file, names  # (name, name in Bangla script) of everyone with a record
        self._owner = owner  # the name of who "the owner" is, if that was ever settled
        self._labels = labels  # whose voice "Voice 2" turned out to be, in this session only: the numbers change every day
        self.rules = rules or Rules()
        self._alike = likeness or Likeness()
        self._lock = threading.RLock()

    def facts(self) -> list[dict]:
        """What it remembers now: each {"fact": ..., "since": the day it was learned, ...}, oldest first."""
        return [f for f in self.everything() if _live(f)]

    def everything(self) -> list[dict]:
        """Also what is quarantined, superseded or merged. A fact's number is its place in this list, counted from 1."""
        try:
            return self._read()
        except (OSError, ValueError):
            log.warning("the memory file cannot be read: %s", self._file.name)
            return []

    def _read(self) -> list[dict]:
        try:
            facts = json.loads(self._file.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return []
        if not isinstance(facts, list) or not all(isinstance(f, dict) and isinstance(f.get("fact"), str) for f in facts):
            raise ValueError("not a list of facts")
        return facts

    @property
    def _copy(self) -> Path:
        return self._file.with_suffix(".before-people.json")

    def _write(self, facts: list[dict]) -> None:
        if self._file.exists() and not self._copy.exists() and not self._file.with_suffix(".moved").exists():
            shutil.copyfile(self._file, self._copy)  # as it was before facts belonged to people
        self._file.with_suffix(".moved").touch()
        _replace(self._file, facts)

    def names(self) -> list[tuple[str, ...]]:
        """What everyone with a record is called, aliases too."""
        return [(*both, *self.rules.aliases.get(both[0], [])) for both in self._names()]

    # --- whose facts, and which of them fit the moment -------------------------------------------------------------

    def _people(self, facts: list[dict]) -> dict[str, re.Pattern]:
        """Everyone's name, with what a fact would call them. Old facts say "the owner"; who that is was chosen on the
        dashboard, or is taken from the facts when they all agree. Otherwise it stays open: a wrong name is worse than none."""
        people = {name: {name, bangla} - {""} for name, bangla in self._names()}
        for name, aliases in self.rules.aliases.items():
            for known, alike in people.items():
                if name.casefold() == known.casefold():
                    alike.update(aliases)
        owner = self._owner()
        if not owner:
            claims = {found[1].casefold() for f in facts
                      if _live(f) and (found := re.search(r"\bowner(?:'s name)? is (?:called |named )?([A-Z\u0980-\u09ff][\w\u0980-\u09ff]+)", f["fact"]))}
            owner = claims.pop() if len(claims) == 1 else ""
        for alike in people.values():
            if owner and owner.casefold() in {a.casefold() for a in alike}:
                alike.add("the owner")
        return {name: re.compile("|".join(rf"(?<!\w){re.escape(a)}(?!\w)" for a in sorted(alike, key=len, reverse=True)), re.I)
                for name, alike in people.items()}

    @staticmethod
    def _whose(fact: dict, people: dict[str, re.Pattern]) -> str:
        if fact.get("who"):
            return fact["who"]
        found = [(m.start(), name) for name, pattern in people.items() if (m := pattern.search(fact["fact"]))]
        return min(found)[1] if found else ""

    def whose(self, fact: dict) -> str:
        """The person a fact is about; empty when it is about the home."""
        return self._whose(fact, self._people(self.facts()))

    def select(self, words: str, present: list[str] = (), speaker: str = "", alone: bool = False) -> tuple[list[tuple[int, dict]], bool]:
        """The facts that fit the moment, each with its number in the file; and whether it was asked to remember something.

        Never someone's private fact, unless they are the one talking and nobody else is there."""
        facts = self.everything()
        people = self._people(facts)
        owner = {n: self._whose(f, people) for n, f in enumerate(facts, 1) if _live(f)}
        allowed = {n: f for n, f in enumerate(facts, 1)
                   if n in owner and (not f.get("private") or (alone and speaker and owner[n].casefold() == speaker.casefold()))}
        wanted = _tokens(words)
        meant = {name for name, pattern in people.items() if pattern.search(words)}
        here = {name.casefold() for name in present}
        score = {}
        for n, f in allowed.items():
            hits = len(wanted & (_tokens(f["fact"]) | _tokens(" ".join(map(str, f.get("words") or [])))))
            score[n] = hits + 2 * (owner[n] in meant)
        fresh = {n: round(self._weight(f), 1) for n, f in allowed.items()}
        best = lambda some, most: sorted(some, key=lambda n: (score[n], fresh[n], n), reverse=True)[:most]
        recall = bool(RECALL.search(words) or ABOUT_ME.search(words))
        about_me = bool(ABOUT_ME.search(words)) and bool(speaker)
        chosen = set(best([n for n, f in allowed.items() if f.get("kind") == "rule" or ("kind" not in f and _RULE.search(f["fact"]))], RULES))
        chosen |= set(best([n for n in allowed if owner[n].casefold() in here], len(allowed) if about_me else ABOUT))
        fitting = best([n for n in allowed if score[n]], SEARCHED if recall else FITTING)
        chosen |= set(fitting)
        if len(chosen) < AT_LEAST:  # a small memory fits whole
            chosen |= set(best([n for n in allowed if not owner[n] and n not in chosen], AT_LEAST - len(chosen)))
        self._used(fitting)
        return [(n, facts[n - 1]) for n in sorted(chosen)], recall and not fitting and not (about_me and chosen)

    def _used(self, numbers: list[int]) -> None:
        """Notes that these were needed, at most once a day, so that they are not dropped when it is full."""
        today = gate.day()
        with self._lock:
            facts = self.everything()
            stale = [n for n in numbers if n <= len(facts) and facts[n - 1].get("used") != today]
            if len(facts) > MOST // 2 and stale:
                for n in stale:
                    facts[n - 1]["used"] = today
                self._write(facts)

    def bring_up(self, present: list[str], today: date | None = None) -> tuple[int, str] | None:
        """One thing worth a kind word now: a birthday today, or how someone's plan went. (its number, what to say)."""
        today = today or gate.moment().date()
        facts = self.everything()
        people, here = self._people(facts), {p.casefold() for p in present}
        for n, f in enumerate(facts, 1):
            if not _live(f):
                continue
            on, about = day_in(f), self._whose(f, people)
            if not on or f.get("private") or f.get("asked") in (on, str(today.year)):
                continue
            if on[-5:] == today.isoformat()[-5:] and (f.get("kind") == "birthday" or re.search(r"\bbirthday\b|\bborn\b", f["fact"], re.I)):
                return n, f"Today is a birthday: {f['fact']}. Wish them well, or remind the people here"
            if f.get("kind") in ("plan", "date") and len(on) == 10 and about.casefold() in here:
                if on < today.isoformat() and date.fromisoformat(on) >= today - timedelta(days=14):
                    return n, f"This was planned for {on}: {f['fact']}. Ask kindly how it went"
        return None

    def brought_up(self, number: int, today: date | None = None) -> None:
        with self._lock:
            facts = self.everything()
            if number <= len(facts):
                on = day_in(facts[number - 1])
                facts[number - 1]["asked"] = on if len(on) == 10 else str((today or gate.moment().date()).year)
                self._write(facts)

    # --- changes ---------------------------------------------------------------------------------------------------

    def change(self, learned: list[str | dict], forget: list[int] = (), heard: Heard | None = None, again: list[int] = (),
               replaced: list[int] = ()) -> list[str]:
        """Adds facts and drops others, given by their number counted from 1. Returns what was new.

        `heard` is the turn of a chat they come from; without it somebody entered them, so they stay. `again` are facts that were said
        once more, and `replaced` those that the new ones correct: they are superseded or marked as a conflict, never dropped."""
        given_by = heard or Heard(lasting=True, confidence=self.rules.unknown_confidence)
        with self._lock:
            try:
                facts = self._read()
            except ValueError:  # kept for the owner to repair, never overwritten
                os.replace(self._file, self._file.with_suffix(".broken.json"))
                facts, forget, again, replaced = [], [], [], []
            before = json.dumps(facts, ensure_ascii=False)
            at = lambda numbers: [facts[n - 1] for n in numbers if 1 <= n <= len(facts)]
            gone, old = {id(f) for f in at(forget)}, at(replaced)
            if not given_by.quarantine:
                for fact in at(again):
                    self._hit(fact, given_by)
            facts = [f for f in facts if id(f) not in gone]
            if gone:
                _unlink(facts)
            new = []
            for given in learned:
                fact = self._take(facts, given, given_by, old)
                if fact:
                    new.append(fact)
            if json.dumps(facts, ensure_ascii=False) != before:
                self._write(_make_room(facts))
            return [f["fact"] for f in new if f.get("status", "active") == "active"]

    def _take(self, facts: list[dict], given: str | dict, heard: Heard, replaced: list[dict] = ()) -> dict | None:
        """Puts one fact in its place: a new one, another sighting of an old one, or one that waits for review. Returns it if it is new."""
        people = self._people(facts)
        fact = _clean(self._named(given, people))
        if fact is None:
            return None
        why = heard.quarantine
        if not heard.lasting or heard.text:  # what somebody typed in themselves is not doubted
            verdict, reason = gate.fact_gate(fact["fact"])
            if verdict == "drop":
                log.info("not kept (%s)", reason)
                return None
            why = why or (reason if verdict == "quarantine" else "")
        self._fill(fact, heard, people, why)
        same = self._find_same(facts, fact, people)
        if same is not None:
            if same.get("status") == "quarantined" and not why:
                self._activate(facts, same, heard, people)
            self._hit(same, heard)
            return None
        facts.append(fact)
        if not why:
            about = [f for f in replaced if any(f is g for g in facts)]
            self._settle(facts, fact, people, about)
        return fact

    def _named(self, given: str | dict, people: dict[str, re.Pattern]) -> str | dict:
        """With the names of people in place of this session's voice numbers and of their other names in "who"."""
        given = {"fact": given} if isinstance(given, str) else given
        if not isinstance(given, dict) or not isinstance(given.get("fact"), str):
            return given
        given = dict(given)
        for label, name in self._labels().items():
            given["fact"] = re.sub(rf"(?<!\w){re.escape(label)}(?!\w)", lambda _: name, given["fact"], flags=re.I)
            if str(given.get("who", "")).casefold() == label.casefold():
                given["who"] = name
        if isinstance(given.get("who"), str):
            given["who"] = next((name for name, pattern in people.items() if pattern.fullmatch(given["who"].strip())), given["who"])
        return given

    def _fill(self, fact: dict, heard: Heard, people: dict[str, re.Pattern], why: str) -> None:
        now, rules = gate.moment(), self.rules
        lasting = heard.lasting or heard.verified
        sure = rules.unknown_confidence if heard.confidence is None else min(max(heard.confidence, 0.0), 1.0)
        fact.update(id=uuid.uuid4().hex[:12], status="quarantined" if why else "active", tier="long_term" if lasting else "session",
                    confidence_score=round(sure, 3), verified=heard.verified and not why, hit_count=1,
                    created_at=gate.iso(now), last_seen_at=gate.iso(now), canonical_key=self._key(fact, people),
                    source_ids=[heard.source_id] if heard.source_id else [], audit_payload=_payload(heard, now))
        if why:
            fact["review_reason"] = why
            fact["expires_at"] = gate.iso(now + timedelta(days=rules.quarantine_days))
        elif not lasting:
            fact["expires_at"] = gate.iso(now + timedelta(hours=rules.session_hours))

    def _about(self, fact: dict, people: dict[str, re.Pattern]) -> str:
        return gate.person_id(self._whose(fact, people))

    def _hash(self, fact: dict, people: dict[str, re.Pattern]) -> str:
        return gate.content_hash(self._about(fact, people), gate.canonical(fact["fact"], people))

    def _key(self, fact: dict, people: dict[str, re.Pattern]) -> str:
        return gate.slot_of(fact, people)[0] or self._hash(fact, people)

    def _find_same(self, facts: list[dict], fact: dict, people: dict[str, re.Pattern]) -> dict | None:
        """The fact that says this already: word for word, or close enough in meaning and heard lately."""
        key = self._hash(fact, people)
        for other in facts:
            if other.get("status") != "superseded" and not _expired(other) and self._hash(other, people) == key:
                while other.get("merged_into_id"):
                    other = next((f for f in facts if f.get("id") == other["merged_into_id"]), {})
                if other and other.get("status") != "superseded":
                    return other
        since = gate.moment() - timedelta(days=self.rules.same_within_days)
        about, status = self._about(fact, people), fact.get("status", "active")
        near = [f for f in facts if f.get("status", "active") == status and not _expired(f) and f.get("kind") == fact.get("kind")
                and f.get("on") == fact.get("on") and bool(f.get("private")) == bool(fact.get("private"))
                and _seen(f) >= since and self._about(f, people) == about]
        alike = self._like(fact, near, people, self.rules.same_from)
        return min(alike, key=lambda f: (not f.get("pinned"), not f.get("verified"), _seen(f, first=True))) if alike else None

    def _like(self, fact: dict, others: list[dict], people: dict[str, re.Pattern], from_: float, loosely: bool = False) -> list[dict]:
        """Those that mean the same, and do not contradict it."""
        if not others:
            return []
        text, texts = gate.canonical(fact["fact"], people), [gate.canonical(f["fact"], people) for f in others]
        slot, value = gate.slot_of(fact, people)
        found = []
        for other, its, near in zip(others, texts, self._alike.of(text, texts)):
            if near < from_ or not self._alike.may_merge(text, its, loosely):
                continue
            their_slot, their_value = gate.slot_of(other, people)
            if (slot or their_slot) and (slot != their_slot or gate.differ(value, their_value)):
                continue
            found.append(other)
        return found

    def _hit(self, fact: dict, heard: Heard) -> None:
        """It was said again. Something said twice, or confirmed, is no longer only for this session."""
        now = gate.moment()
        if heard.source_id and heard.source_id in fact.get("source_ids", []):
            return  # the same turn, thought about twice
        fact["hit_count"] = fact.get("hit_count", 1) + 1
        fact["last_seen_at"] = gate.iso(now)
        if heard.source_id:
            fact["source_ids"] = fact.get("source_ids", []) + [heard.source_id]
        if payload := _payload(heard, now):
            fact["audit_payload"] = (fact.get("audit_payload", []) + payload)[-20:]
        if heard.quarantine:
            return  # words it was not sure of confirm nothing
        if heard.confidence is not None:
            fact["confidence_score"] = max(fact.get("confidence_score", 0.0), round(heard.confidence, 3))
        if heard.verified:
            fact["verified"] = True
        if fact.get("status", "active") == "active":
            fact.pop("expires_at", None)
            if fact.get("tier") == "session":
                fact["tier"] = "long_term"

    def _activate(self, facts: list[dict], fact: dict, heard: Heard, people: dict[str, re.Pattern]) -> None:
        """A quarantined fact turned out to be right."""
        fact.update(status="active", tier="long_term", verified=heard.verified)
        for name in ("expires_at", "review_reason"):
            fact.pop(name, None)
        if heard.confidence is not None:
            fact["confidence_score"] = max(fact.get("confidence_score", 0.0), round(heard.confidence, 3))
        self._settle(facts, fact, people)

    def _settle(self, facts: list[dict], fact: dict, people: dict[str, re.Pattern], replaced: list[dict] = ()) -> None:
        """What a fact contradicts is superseded if this one is surer and verified. Otherwise both stay, for a human to decide."""
        slot, value = gate.slot_of(fact, people)
        against = [f for f in facts if f is not fact and _live(f) and (any(f is r for r in replaced)
                   or (slot and (theirs := gate.slot_of(f, people))[0] == slot and gate.differ(value, theirs[1])))]
        for old in against:
            surer = fact.get("confidence_score", 0.0) > old.get("confidence_score", self.rules.unknown_confidence)
            if surer and fact.get("verified") and not old.get("pinned"):
                self._supersede(facts, old, fact)
            else:
                _link(old, fact)

    @staticmethod
    def _supersede(facts: list[dict], old: dict, new: dict) -> None:
        old.update(status="superseded", superseded_by_id=_id(new))
        _id(old)
        _unlink(facts, old["id"])

    def _weight(self, fact: dict) -> float:
        """How fresh it still is, from 1 down to 0. What is pinned or verified does not fade, and repeats make it fade slower."""
        if fact.get("pinned") or fact.get("verified"):
            return 1.0
        age = max((gate.moment() - _seen(fact)).total_seconds() / 86400, 0.0)
        return 0.5 ** (age / (self.rules.half_life_days * (1 + math.log2(max(fact.get("hit_count", 1), 1)))))

    # --- review and cleaning up ------------------------------------------------------------------------------------

    def review(self, id_: str, how: str) -> bool:
        """The owner decides about one fact: "keep" it (the ones it conflicts with are superseded), "both", "pin", "unpin", "restore" or
        "forget". False if there is no such fact, or it does not apply."""
        with self._lock:
            facts = self.everything()
            fact = next((f for f in facts if id_ and f.get("id") == id_), None)
            if fact is None:
                return False
            status, people = fact.get("status", "active"), self._people(facts)
            rivals = [f for f in facts if f.get("id") in fact.get("conflicts_with", [])]
            if how == "keep" and status in ("active", "quarantined"):
                for other in rivals:
                    self._supersede(facts, other, fact)
                if status == "quarantined":
                    self._activate(facts, fact, Heard(verified=True), people)
                fact.update(verified=True, tier="long_term")
                fact.pop("expires_at", None)
            elif how == "both" and rivals:
                _unlink(facts, fact["id"])
                for f in (fact, *rivals):
                    f.update(verified=True, tier="long_term")
                    f.pop("expires_at", None)
            elif how == "pin" and status in ("active", "quarantined"):
                fact["pinned"] = True
            elif how == "unpin" and fact.get("pinned"):
                del fact["pinned"]
            elif how == "restore" and status in ("superseded", "merged"):
                by = next((f for f in facts if f.get("id") == fact.get("superseded_by_id" if status == "superseded" else "merged_into_id")), None)
                fact.update(status="active", tier="long_term", verified=True)
                fact.pop("superseded_by_id", None), fact.pop("merged_into_id", None)
                if status == "superseded" and by is not None and by.get("status", "active") == "active":
                    self._supersede(facts, by, fact)  # the two change places
                elif by is not None:
                    by["source_ids"] = [s for s in by.get("source_ids", []) if s != fact["id"]]
            elif how == "forget":
                facts.remove(fact)
                _unlink(facts)
            else:
                return False
            self._write(facts)
            return True

    def tidy(self, now: datetime | None = None) -> tuple[int, int]:
        """Removes what has expired, and makes one summary of many near-doubles. Returns how many of each.

        Facts from before they had a status are left alone until their owner agreed to move them, see pet.migrate."""
        now = now or gate.moment()
        with self._lock:
            facts = self.everything()
            kept = [f for f in facts if f.get("status", "active") not in ("active", "quarantined") or not _expired(f, now)]
            gone = len(facts) - len(kept)
            if gone:
                _unlink(kept)
            made = self._compact(kept, now)
            if gone or made:
                self._write(kept)
            return gone, made

    def _compact(self, facts: list[dict], now: datetime) -> int:
        people, rules = self._people(facts), self.rules
        left = [f for f in facts if f.get("created_at") and _live(f, now) and f.get("tier") == "long_term" and not f.get("pinned")
                and not f.get("verified") and not f.get("conflicts_with") and f.get("kind") not in (*KEPT, "rule")
                and not gate.slot_of(f, people)[0] and not _LASTING.search(f["fact"])
                and _seen(f) <= now - timedelta(days=rules.compact_after_days)]
        made = 0
        while left:
            first, *left = left
            near = [f for f in left if f.get("kind") == first.get("kind") and bool(f.get("private")) == bool(first.get("private"))
                    and self._about(f, people) == self._about(first, people)]
            group = [first, *self._like(first, near, people, rules.compact_from, loosely=True)]
            if len(group) < rules.compact_at:
                continue
            left = [f for f in left if not any(f is g for g in group)]
            newest = max(group, key=_seen)
            times = sum(f.get("hit_count", 1) for f in group)
            days = gate.day(min(_seen(f, first=True) for f in group)), gate.day(_seen(newest))
            text = newest["fact"].rstrip(" .।")[:LONGEST - 50]
            summary = {"fact": f"{text} ({times} times, {' to '.join(dict.fromkeys(days))}).", "since": days[0],
                       **{k: newest[k] for k in ("who", "kind", "private", "words") if k in newest},
                       "id": uuid.uuid4().hex[:12], "status": "active", "tier": "long_term", "verified": False, "hit_count": times,
                       "confidence_score": round(sum(f.get("confidence_score", 0.0) for f in group) / len(group), 3),
                       "created_at": gate.iso(now), "last_seen_at": gate.iso(_seen(newest)), "source_ids": [_id(f) for f in group], "audit_payload": []}
            summary["canonical_key"] = self._key(summary, people)
            for f in group:
                f.update(status="merged", merged_into_id=summary["id"])
            facts.append(summary)
            made += 1
        return made

    def edit(self, old: str, new: str) -> bool:
        """Changes the words of one fact, and keeps whose it is."""
        new = " ".join(new.split())[:LONGEST]
        with self._lock:
            facts = self.everything()
            fact = next((f for f in facts if f["fact"] == old and _live(f)), None)
            if fact is None or not new or any(_same(f["fact"]) == _same(new) for f in facts if f is not fact and _live(f)):
                return False
            fact["fact"] = new
            for stale in ("words", "slot", "value"):
                fact.pop(stale, None)
            if "canonical_key" in fact:
                fact["canonical_key"] = self._key(fact, self._people(facts))
            self._write(facts)
            return True

    def forget_person(self, name: str) -> int:
        """Removes every fact that is about someone or mentions them, also from the copy of the old memory."""
        with self._lock:
            gone = 0
            for file in (self._file, self._copy):
                try:
                    facts = json.loads(file.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                people = self._people(facts)
                pattern = next((p for n, p in people.items() if n.casefold() == name.casefold()), re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.I))
                kept = [f for f in facts if (f.get("who") or "").casefold() != name.casefold() and not pattern.search(f["fact"])]
                scrubbed = _scrub(kept, pattern)
                if len(kept) < len(facts) or scrubbed:
                    _unlink(kept)
                    _replace(file, kept)
                    gone += (len(facts) - len(kept)) * (file == self._file)
            return gone


def _live(fact: dict, now: datetime | None = None) -> bool:
    """Whether it may be told to the language model: nothing quarantined, superseded, merged or past its time."""
    if fact.get("status", "active") != "active":
        return False
    return not _expired(fact, now)


def _expired(fact: dict, now: datetime | None = None) -> bool:
    if fact.get("pinned") or fact.get("verified") or fact.get("conflicts_with") or not fact.get("expires_at"):
        return False
    return gate.moment(fact["expires_at"]) <= (now or gate.moment())


def _id(fact: dict) -> str:
    """Its id. Facts from before they had one get it when something has to point to them."""
    return fact.setdefault("id", uuid.uuid4().hex[:12])


def _link(one: dict, other: dict) -> None:
    for a, b in ((one, other), (other, one)):
        if _id(b) not in a.setdefault("conflicts_with", []):
            a["conflicts_with"].append(_id(b))


def _unlink(facts: list[dict], *ids: str) -> None:
    """Removes these conflicts, and every pointer to a fact that is gone."""
    there = {f["id"] for f in facts if "id" in f} - set(ids)
    for f in facts:
        if "conflicts_with" in f:
            f["conflicts_with"] = [i for i in f["conflicts_with"] if i in there]
            if not f["conflicts_with"] or f.get("id") in ids:
                del f["conflicts_with"]


def _scrub(facts: list[dict], pattern: re.Pattern) -> bool:
    """Removes the words as heard wherever they mention someone who is to be forgotten."""
    found = False
    for f in facts:
        heard = f.get("audit_payload") or []
        kept = [h for h in heard if not pattern.search(h.get("raw", ""))]
        if len(kept) < len(heard):
            f["audit_payload"], found = kept, True
    return found


def _seen(fact: dict, first: bool = False) -> datetime:
    """When it was last said, or first."""
    for name in ("created_at", "since") if first else ("last_seen_at", "created_at", "since"):
        try:
            return gate.moment(fact[name])
        except (KeyError, TypeError, ValueError):  # missing, or edited by hand
            continue
    return gate.moment(0.0)


def _payload(heard: Heard, now: datetime) -> list[dict]:
    """The words as they were heard, unless there is a secret in them."""
    if not heard.text:
        return []
    return [{"source_id": heard.source_id, "at": gate.iso(now), "raw": "(left out)" if _SECRET.search(heard.text) else heard.text[:1000]}]


def _clean(given: str | dict) -> dict | None:
    """A fact ready to be kept, or None for one that must not be."""
    given = {"fact": given} if isinstance(given, str) else given
    if not isinstance(given, dict) or not isinstance(given.get("fact"), str):
        return None
    text = " ".join(given["fact"].split())[:LONGEST]
    if not text or _SECRET.search(text):
        return None
    fact = {"fact": text, "since": gate.day()}
    if isinstance(given.get("who"), str) and given["who"].strip():
        fact["who"] = given["who"].strip()[:40]
    if given.get("kind") in KINDS:
        fact["kind"] = given["kind"]
    if isinstance(given.get("on"), str) and re.fullmatch(r"(?:\d{4}-)?\d\d-\d\d", given["on"]):
        try:
            date.fromisoformat(given["on"] if len(given["on"]) == 10 else f"2000-{given['on']}")
            fact["on"] = given["on"]
        except ValueError:
            pass
    if given.get("private") is True and "who" in fact:
        fact["private"] = True
    for name in ("slot", "value"):
        if isinstance(given.get(name), str) and given[name].strip():
            fact[name] = given[name].strip()[:60]
    words = [w[:30] for w in given.get("words") or [] if isinstance(w, str)] if isinstance(given.get("words"), list) else []
    if words:
        fact["words"] = words[:8]
    return fact


def _make_room(facts: list[dict]) -> list[dict]:
    """Drops what is oldest and was never needed. Names, birthdays and family stay."""
    extra = sum(f.get("status", "active") == "active" for f in facts) - MOST
    if extra <= 0:
        return facts
    lasting = lambda f: bool(f.get("pinned") or f.get("verified")) + (f.get("kind") in KEPT or ("kind" not in f and bool(_LASTING.search(f["fact"]))))
    order = sorted((i for i, f in enumerate(facts) if f.get("status", "active") == "active" and not f.get("pinned") and not f.get("verified")),
                   key=lambda i: (lasting(facts[i]), f_used(facts[i]), i))
    gone = set(order[:extra])
    kept = [f for i, f in enumerate(facts) if i not in gone]
    _unlink(kept)
    return kept


def f_used(fact: dict) -> str:
    return str(fact.get("used") or "")


def _replace(file: Path, content) -> None:
    part = file.with_suffix(".part")
    part.write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, file)  # all or nothing, also when the power fails


class Talks:
    """The last talk, word for word, and short summaries of the ones before. Without a file nothing outlives a restart."""

    MOST = 200  # summaries
    FRESH = 12 * 3600.0  # after this long the last talk is only a summary

    def __init__(self, file: Path | None = None) -> None:
        self._file, self._lock = file, threading.RLock()
        self._now = {"history": [], "who": [], "open": False, "at": 0.0, "summaries": []}
        try:
            saved = json.loads(file.read_text(encoding="utf-8")) if file else {}
            if isinstance(saved, dict) and isinstance(saved.get("summaries", []), list) and isinstance(saved.get("history", []), list):
                self._now.update({k: v for k, v in saved.items() if k in self._now})
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            log.warning("the file with past talks cannot be read, so it is set aside")
            os.replace(file, file.with_suffix(".broken.json"))

    def last(self) -> tuple[list[dict[str, str]], list[str], bool]:
        """(what was said, who was there, whether it still needs a summary)."""
        if time.time() - self._now["at"] > self.FRESH and not self._now["open"]:
            return [], [], False
        return list(self._now["history"]), list(self._now["who"]), bool(self._now["open"])

    def keep(self, history: list[dict[str, str]], who: list[str], open_: bool) -> None:
        self._save(history=history, who=who, open=open_, at=time.time())

    def add(self, summary: str, who: list[str]) -> None:
        line = {"day": gate.day(), "who": who, "text": " ".join(summary.split())[:400]}
        self._save(summaries=(self._now["summaries"] + [line])[-self.MOST:])

    def all(self) -> list[dict]:
        return list(self._now["summaries"])

    def fitting(self, words: str, present: list[str], most: int = 3) -> list[dict]:
        """The newest summaries, and older ones the words are about; only of talks that somebody here took part in,
        or with nobody it knew."""
        here = {p.casefold() for p in present}
        mine = [s for s in self._now["summaries"] if not s.get("who") or here & {w.casefold() for w in s["who"]}]
        wanted = _tokens(words)
        older = [s for s in mine[:-most] if RECALL.search(words) and wanted & _tokens(s["text"])]
        return older[-5:] + mine[-most:]

    def forget_person(self, name: str) -> None:
        pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.I)
        there = lambda who: name.casefold() in {w.casefold() for w in who}
        self._save(summaries=[s for s in self._now["summaries"] if not there(s.get("who", [])) and not pattern.search(s["text"])],
                   history=[], who=[], open=False)

    def _save(self, **changes) -> None:
        with self._lock:
            self._now.update(changes)
            if self._file:
                _replace(self._file, self._now)
