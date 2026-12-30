"""What Bumble Q was taught. It stays in files on this computer, so it survives a restart.

A fact belongs to a person or to the home. Only the facts that fit the moment are sent along with a talk, see select().
Summaries of past talks, and the last talk itself, are in Talks.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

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
    """

    def __init__(self, file: Path = FILE, names: Callable[[], list[tuple[str, str]]] = lambda: [],
                 owner: Callable[[], str] = lambda: "") -> None:
        self._file, self._names = file, names  # (name, name in Bangla script) of everyone with a record
        self._owner = owner  # the name of who "the owner" is, if that was ever settled
        self._lock = threading.RLock()

    def facts(self) -> list[dict]:
        """Each {"fact": ..., "since": the day it was learned, ...}, oldest first."""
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

    # --- whose facts, and which of them fit the moment -------------------------------------------------------------

    def _people(self, facts: list[dict]) -> dict[str, re.Pattern]:
        """Everyone's name, with what a fact would call them. Old facts say "the owner"; who that is was chosen on the
        dashboard, or is taken from the facts when they all agree. Otherwise it stays open: a wrong name is worse than none."""
        people = {name: {name, bangla} - {""} for name, bangla in self._names()}
        owner = self._owner()
        if not owner:
            claims = {found[1].casefold() for f in facts
                      if (found := re.search(r"\bowner(?:'s name)? is (?:called |named )?([A-Z\u0980-\u09ff][\w\u0980-\u09ff]+)", f["fact"]))}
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
        facts = self.facts()
        people = self._people(facts)
        owner = {n: self._whose(f, people) for n, f in enumerate(facts, 1)}
        allowed = {n: f for n, f in enumerate(facts, 1)
                   if not f.get("private") or (alone and speaker and owner[n].casefold() == speaker.casefold())}
        wanted = _tokens(words)
        meant = {name for name, pattern in people.items() if pattern.search(words)}
        here = {name.casefold() for name in present}
        score = {}
        for n, f in allowed.items():
            hits = len(wanted & (_tokens(f["fact"]) | _tokens(" ".join(map(str, f.get("words") or [])))))
            score[n] = hits + 2 * (owner[n] in meant)
        best = lambda some, most: sorted(some, key=lambda n: (score[n], n), reverse=True)[:most]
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
        today = date.today().isoformat()
        with self._lock:
            facts = self.facts()
            stale = [n for n in numbers if n <= len(facts) and facts[n - 1].get("used") != today]
            if len(facts) > MOST // 2 and stale:
                for n in stale:
                    facts[n - 1]["used"] = today
                self._write(facts)

    def bring_up(self, present: list[str], today: date | None = None) -> tuple[int, str] | None:
        """One thing worth a kind word now: a birthday today, or how someone's plan went. (its number, what to say)."""
        today = today or date.today()
        facts = self.facts()
        people, here = self._people(facts), {p.casefold() for p in present}
        for n, f in enumerate(facts, 1):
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
            facts = self.facts()
            if number <= len(facts):
                on = day_in(facts[number - 1])
                facts[number - 1]["asked"] = on if len(on) == 10 else str((today or date.today()).year)
                self._write(facts)

    # --- changes ---------------------------------------------------------------------------------------------------

    def change(self, learned: list[str | dict], forget: list[int] = ()) -> list[str]:
        """Adds facts and drops others, given by their number counted from 1. Returns what was new."""
        with self._lock:
            try:
                facts = self._read()
            except ValueError:  # kept for the owner to repair, never overwritten
                os.replace(self._file, self._file.with_suffix(".broken.json"))
                facts, forget = [], []
            kept = [f for n, f in enumerate(facts, 1) if n not in set(forget)]
            known = {_same(f["fact"]) for f in kept}
            new = []
            for given in learned:
                fact = _clean(given)
                if fact and _same(fact["fact"]) not in known:
                    known.add(_same(fact["fact"]))
                    new.append(fact)
            if new or len(kept) != len(facts):
                self._write(_make_room(kept + new))
            return [f["fact"] for f in new]

    def edit(self, old: str, new: str) -> bool:
        """Changes the words of one fact, and keeps whose it is."""
        new = " ".join(new.split())[:LONGEST]
        with self._lock:
            facts = self.facts()
            fact = next((f for f in facts if f["fact"] == old), None)
            if fact is None or not new or any(_same(f["fact"]) == _same(new) for f in facts if f is not fact):
                return False
            fact["fact"] = new
            fact.pop("words", None)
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
                if len(kept) < len(facts):
                    _replace(file, kept)
                    gone += (len(facts) - len(kept)) * (file == self._file)
            return gone


def _clean(given: str | dict) -> dict | None:
    """A fact ready to be kept, or None for one that must not be."""
    given = {"fact": given} if isinstance(given, str) else given
    if not isinstance(given, dict) or not isinstance(given.get("fact"), str):
        return None
    text = " ".join(given["fact"].split())[:LONGEST]
    if not text or _SECRET.search(text):
        return None
    fact = {"fact": text, "since": date.today().isoformat()}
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
    words = [w[:30] for w in given.get("words") or [] if isinstance(w, str)] if isinstance(given.get("words"), list) else []
    if words:
        fact["words"] = words[:8]
    return fact


def _make_room(facts: list[dict]) -> list[dict]:
    """Drops what is oldest and was never needed. Names, birthdays and family stay."""
    extra = len(facts) - MOST
    if extra <= 0:
        return facts
    lasting = lambda f: f.get("kind") in KEPT or ("kind" not in f and bool(_LASTING.search(f["fact"])))
    order = sorted(range(len(facts)), key=lambda i: (lasting(facts[i]), f_used(facts[i]), i))
    gone = set(order[:extra])
    return [f for i, f in enumerate(facts) if i not in gone]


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
        line = {"day": date.today().isoformat(), "who": who, "text": " ".join(summary.split())[:400]}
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
