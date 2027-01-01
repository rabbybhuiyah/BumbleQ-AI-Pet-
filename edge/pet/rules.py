"""The rules for what Bumble Q may keep: what is too little to save, what waits for a human, and what counts as the same.

Everything that can be tuned is in Rules. To change something, write only that to edge/pet-memory-rules.json, such as
{"session_hours": 48, "aliases": {"Rabby": ["Rabi Bhaiya", "Robbie"]}}, and start Bumble Q again.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-memory-rules.json"
MODEL = Path(__file__).resolve().parents[1] / "pet-models" / "memory-embedding"  # model.onnx and tokenizer.json, if installed
DHAKA = timezone(timedelta(hours=6))
UNCLEAR = "Unclear voice"


@dataclass(frozen=True)
class Rules:
    low_confidence: float = 0.5  # a line that mixes languages, heard less surely than this, waits for review
    garbled_below: float = 0.35  # any line heard less surely than this does
    unknown_confidence: float = 0.5  # for what was saved without saying how sure it was
    session_hours: float = 24.0  # how long something said once in a chat is kept, unless it is confirmed or repeated
    quarantine_days: float = 30.0  # then what nobody reviewed is removed
    same_from: float = 0.90  # cosine similarity from which two memories are one
    same_within_days: float = 30.0  # and how recently the older one must have been heard
    half_life_days: float = 90.0  # a memory counts half as much after this long; repeats slow that down
    compact_at: int = 5  # so many near-doubles become one summary
    compact_from: float = 0.85  # how alike they must be
    compact_after_days: float = 7.0  # memories younger than this are left alone
    tidy_hours: float = 6.0  # how often it cleans up
    events_days: float = 30.0  # how long what it saw and did is kept
    observe_seconds: float = 30.0  # at most one observation in this time
    aliases: dict = field(default_factory=lambda: {"Rabby": ["Rabi Bhaiya", "Rabby Bhaiya", "Rabby bhai"]})


_RATIOS = ("low_confidence", "garbled_below", "unknown_confidence", "same_from", "compact_from")


def load(file: Path = FILE) -> Rules:
    """The rules in the file; anything unusable is reported and keeps its default."""
    try:
        given = json.loads(file.read_text(encoding="utf-8-sig"))
        if not isinstance(given, dict):
            raise ValueError
    except FileNotFoundError:
        return Rules()
    except (OSError, ValueError):
        log.warning("%s cannot be read, using the defaults", file.name)
        return Rules()
    good = {}
    for f in fields(Rules):
        if f.name not in given:
            continue
        value = given.pop(f.name)
        if f.name == "aliases":
            ok = isinstance(value, dict) and all(isinstance(v, list) and all(isinstance(a, str) and a.strip() for a in v) for v in value.values())
        else:
            ok = type(value) in (int, float) and math.isfinite(value) and value > 0 and not (f.name in _RATIOS and value > 1) \
                and not (f.name == "compact_at" and (type(value) is not int or value < 2))
        if ok:
            good[f.name] = value
        else:
            log.warning("%s: %s cannot be %r, using the default", file.name, f.name, value)
    if given:
        log.warning("%s: unknown rules %s", file.name, ", ".join(sorted(given)))
    return Rules(**good)


# --- time: always Dhaka's, whatever the computer is set to ------------------------------------------------------------

def moment(when: datetime | str | float | None = None) -> datetime:
    """A time in Dhaka. One without a zone is taken to be Dhaka's already."""
    if when is None:
        return datetime.now(DHAKA)
    if isinstance(when, (int, float)):
        return datetime.fromtimestamp(when, DHAKA)
    if isinstance(when, str):
        when = datetime.fromisoformat(when)
    return when.replace(tzinfo=DHAKA) if when.tzinfo is None else when.astimezone(DHAKA)


def iso(when: datetime | str | float | None = None) -> str:
    return moment(when).isoformat(timespec="seconds")


def day(when: datetime | str | float | None = None) -> str:
    return moment(when).date().isoformat()


# --- gates: is a line worth keeping at all? -------------------------------------------------------------------------

@dataclass(frozen=True)
class Heard:
    """One turn of a chat, and how sure it is of it."""
    text: str = ""  # as it was heard, with its label
    voice: str = ""
    confidence: float | None = None  # 0..1, from the speech recogniser
    seconds: float | None = None  # how long it was
    source_id: str = ""
    verified: bool = False  # someone clearly asked to keep it, or corrected it
    lasting: bool = False  # not only for this session
    quarantine: str = ""  # why it must wait for review; empty if it need not


_WORD = re.compile(r"[^\W_](?:[^\W_]|[\u0980-\u09ff'’])*")
_FILLERS = frozenset("uh um uhm hmm hm mm mhm ah eh er oh huh ooh aah উম উহ আহ হুম উঁ এ ও আ".split())
# A word that carries an intent or a change of state, so that even a very short line can matter.
_TELLING = frozenset("""yes yeah yep no nope ok okay sure stop remember forget call named name my i'm im i am is not like likes love loves hate want need sick sad
 happy angry tired hungry sleepy home moved married born birthday হ্যাঁ হ্যা না জি জ্বি ঠিক মনে রাখো রেখো ভুলে আমার আমি নাম ভালো খারাপ অসুস্থ খুশি রাগ ক্লান্ত""".split())
_BANGLISH = frozenset("""ami amar amake tumi tomar tomake apni apnar kemon acho achen ache bhalo valo kharap koro korbo korte korchi korsi khabo khai jabo jai
 ki keno kothay kobe ekta amra tora hobe hoise hoyeche nai nei bolo bolbo bhai bhaiya accha achha shob sob ekhon ajke kalke onek""".split())


def words_of(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFC", text).casefold())


def too_little(text: str, seconds: float | None = None, names: Iterable[str] = ()) -> bool:
    """Empty, a filler, or one stray word: an artifact of the recogniser rather than something said."""
    words = [w for w in words_of(strip_labels(text)) if w not in _FILLERS]
    if not words:
        return True
    if len(words) > 1 and (seconds is None or seconds >= 1.0):
        return False
    known = {w for name in names for w in words_of(name)}
    return not any(w in _TELLING or w in known for w in words)


def mixed(text: str, names: Iterable[str] = ()) -> bool:
    """Whether a line is in more than one language or script. Names do not count."""
    known = {w for name in names for w in words_of(name)} | {"bumble", "q"}
    words = [w for w in words_of(strip_labels(text)) if w not in known]
    bangla = any("\u0980" <= w[0] <= "\u09ff" for w in words)
    latin = [w for w in words if "a" <= w[0] <= "z"]
    banglish = [w for w in latin if w in _BANGLISH]
    return bool(bangla and latin) or len(banglish) >= 2 or bool(banglish and len(banglish) * 3 >= len(latin) and len(latin) > 1)


def doubt(text: str, voice: str, confidence: float | None, rules: Rules, names: Iterable[str] = ()) -> str:
    """Why a line must wait for review, or nothing."""
    if voice == UNCLEAR or text.startswith(f"[{UNCLEAR}]"):
        return "unclear voice"
    if confidence is None:
        return ""
    if confidence < rules.garbled_below:
        return "heard badly"
    return "mixed languages, not heard clearly" if confidence < rules.low_confidence and mixed(text, names) else ""


_QUOTE = re.compile(r"^[^\"“'‘]{1,40}\b(?:said|says|asked)\b:?\s*[\"“'‘]([^\"“”]+?)[\"”'’]\s*[.?!]*$", re.I)
_VOICE = re.compile(r"\bvoice \d+\b|\bunclear voice\b", re.I)
_PET = r"\b(?:bumble(?: q)?|q|the (?:robot|pet))"
_SEEN = re.compile(_PET + r" (?:sees|can see|saw|is seeing|is looking at)\b|\b(?:is|are) in view\b", re.I)
_DONE = re.compile(_PET + r"(?:'s head)? (?:turned|looked|moved|nodded|is now (?:happy|curious|alert|sleepy|hurt|annoyed))\b"
                   r"|\b(?:asked|told) (?:bumble(?: q)?|q|the (?:robot|pet)) to (?:look|turn|nod|shake|move)\b", re.I)


def fact_gate(fact: str) -> tuple[str, str]:
    """What to do with a finished fact: ("keep" | "quarantine" | "drop", why)."""
    if _SEEN.search(fact):
        return "drop", "something seen, which is an observation and not a memory"
    if _DONE.search(fact):
        return "drop", "a movement or a mood, which goes to the event log"
    if quote := _QUOTE.match(fact):
        return ("drop", "one stray word") if too_little(quote[1]) else ("quarantine", "only repeats words, without a meaning")
    if _VOICE.search(fact):
        return "quarantine", "nobody knows whose voice this was"
    return "keep", ""


# --- one way to write everything, so that the same thing looks the same -------------------------------------------------

_LABEL = re.compile(r"^\s*(?:\[[^\]]{1,60}\]\s*|(?:talk to me|what i see|move my head|my feelings|what i remember|you|person|pet|bumble q|voice \d+|unclear voice)\s*[:>|]\s*)+", re.I)
_DROPPED = {"a", "an", "the", "is", "are", "that", "very", "really", "s"}


def strip_labels(text: str) -> str:
    return _LABEL.sub("", text)


def person_id(name: str) -> str:
    return "-".join(words_of(name)) or "home"


def canonical(text: str, people: dict[str, re.Pattern] | None = None) -> str:
    """The text without labels, punctuation and words that change nothing, and with one id for each person."""
    text = " ".join(strip_labels(unicodedata.normalize("NFC", text)).split())
    for name, pattern in (people or {}).items():
        text = pattern.sub(f" {person_id(name)} ", text)
    return " ".join(w for w in re.findall(r"[^\W_](?:[^\W_]|[\u0980-\u09ff])*", text.casefold()) if w not in _DROPPED)


def content_hash(who: str, canonical_text: str) -> str:
    return hashlib.sha256(f"{who}\n{canonical_text}".encode()).hexdigest()


# What a person can have only one of. Something else in the same slot is a change or a contradiction.
_S = r"^(?P<who>.+?)"
_SLOTS = [(slot, re.compile(pattern, re.I)) for slot, pattern in (
    ("favourite_{x}", _S + r"(?:'s)? favou?rite (?P<x>[\w ]{2,30}?) is (?P<value>.+)$"),
    ("birthday", _S + r"(?:'s birthday is(?: on)?| was born on) (?P<value>.+)$"),
    ("{x}", _S + r"(?:'s)? (?P<x>wife|husband|mother|father)(?:'s name is| is (?:called|named)) (?P<value>[^\s;,]+(?: [^\s;,]+)?)[;,.]?.*$"),
    ("name", _S + r"(?:'s name is| is (?:called|named)) (?P<value>.+)$"),
    ("home", _S + r" (?:now )?(?:lives in|moved to) (?P<value>.+)$"),
    ("work", _S + r" (?:now )?works (?:at|in|for|as) (?P<value>.+)$"),
    ("location", _S + r" is (?:now )?(?:in|at) (?P<value>.+)$"),
    ("mood", _S + r" is (?:now |feeling )?(?P<value>happy|sad|angry|tired|sick|ill|bored|excited|upset|worried|nervous|calm|sleepy)\b.*$"),
    ("taste_{x}", _S + r" (?P<no>dislikes|hates|does not like|doesn't like) (?P<x>.+)$"),
    ("taste_{x}", _S + r" (?:likes|loves|enjoys) (?P<x>.+)$"))]
_MANY = re.compile(r"\b(?:friend|brother|sister|son|daughter|teacher|cousin|uncle|aunt|colleague|cat|dog|pet)\b")  # one may have several
SINGLE = re.compile(r"(?:name|birthday|home|work|location|mood|wife|husband|mother|father|age|favourite_\w+)")


def slot_of(fact: dict, people: dict[str, re.Pattern] | None = None) -> tuple[str, str]:
    """(entity.slot, its value), or two empty strings for a fact that can stand beside any other."""
    text = fact["fact"].strip().rstrip(".!।")
    for slot, pattern in _SLOTS:
        if found := pattern.match(text):
            parts = found.groupdict()
            entity = canonical(parts["who"], people)
            if not entity or len(entity.split()) > 4 or (slot == "name" and _MANY.search(entity)):
                continue
            x = canonical(parts.get("x") or "", people).replace(" ", "_")
            value = ("no" if parts.get("no") else "yes") if slot.startswith("taste") else canonical(parts["value"], people)
            return f"{entity.replace(' ', '-')}.{slot.format(x=x)}", value
    slot, value = fact.get("slot"), fact.get("value")  # as the language model named it
    if isinstance(slot, str) and isinstance(value, str) and fact.get("who"):
        slot = "_".join(words_of(slot.replace("favorite", "favourite").replace("_", " ")))
        if SINGLE.fullmatch(slot) and value.strip():
            return f"{canonical(fact['who'], people).replace(' ', '-')}.{slot}", canonical(value, people)
    return "", ""


def differ(one: str, other: str) -> bool:
    """Whether two values of one slot cannot both be true. "Dhaka" and "Dhaka, Bangladesh" can."""
    a, b = one.split(), other.split()
    return bool(a and b) and a != b and not (set(a) <= set(b) or set(b) <= set(a))


# --- alike in meaning -----------------------------------------------------------------------------------------------

_NOT = re.compile(r"\b(?:not|no|never|dislikes?|hates?|without|cannot)\b|n't\b|(?:^|\s)(?:না|নেই|নয়)(?=\s|$)", re.I)
_DATE = re.compile(r"\b\d{4}-\d\d-\d\d\b")


def _stem(word: str) -> str:
    return re.sub(r"(?:ing|ed|es|s)$", "", word) if len(word) > 4 else word


class Likeness:
    """How alike two texts are. With a sentence model in edge/pet-models/memory-embedding it compares what they mean; without
    one it compares their letters, and then it only trusts a match when the words are the same too."""

    def __init__(self, embed: Callable[[list[str]], np.ndarray] | None = None, folder: Path = MODEL) -> None:
        self._embed = embed or _model(folder)
        self.meaning = self._embed is not None
        self._known: dict[str, np.ndarray] = {}

    def vectors(self, texts: list[str]) -> np.ndarray:
        missing = list(dict.fromkeys(t for t in texts if t not in self._known))
        if missing:
            if len(self._known) > 5000:
                self._known.clear()
                missing = list(dict.fromkeys(texts))
            rows = np.asarray(self._embed(missing) if self._embed else [_letters(t) for t in missing], np.float32)
            rows /= np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-9)
            self._known.update(zip(missing, rows))
        return np.stack([self._known[t] for t in texts])

    def of(self, text: str, others: list[str]) -> np.ndarray:
        rows = self.vectors([text, *others])
        return rows[1:] @ rows[0]

    def may_merge(self, one: str, other: str, loosely: bool = False) -> bool:
        """Similar sentences can still say different things: other numbers, a "not", or other words."""
        numbers = lambda t: re.findall(r"\d+", _DATE.sub("", t) if loosely else t)
        if numbers(one) != numbers(other) or bool(_NOT.search(one)) != bool(_NOT.search(other)):
            return False
        return loosely or self.meaning or [_stem(w) for w in one.split()] == [_stem(w) for w in other.split()]


def _letters(text: str) -> np.ndarray:
    """Counts of its words and letter triples, in a vector of fixed length."""
    row = np.zeros(1024, np.float32)
    for word in text.split():
        padded = f" {word} "
        for piece in (padded, *(padded[i:i + 3] for i in range(len(padded) - 2))):
            row[int.from_bytes(hashlib.blake2b(piece.encode(), digest_size=4).digest(), "big") % len(row)] += 1
    return row


def _model(folder: Path) -> Callable[[list[str]], np.ndarray] | None:
    if not (folder / "model.onnx").exists() or not (folder / "tokenizer.json").exists():
        return None
    try:
        import onnxruntime
        from tokenizers import Tokenizer

        tokens = Tokenizer.from_file(str(folder / "tokenizer.json"))
        tokens.enable_truncation(128)
        tokens.enable_padding()
        session = onnxruntime.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])
    except Exception as exc:  # a damaged model must not end the pet
        log.warning("the model that compares memories cannot be used: %s", type(exc).__name__)
        return None
    wanted = {i.name for i in session.get_inputs()}

    def embed(texts: list[str]) -> np.ndarray:
        rows = tokens.encode_batch(texts)
        mask = np.array([r.attention_mask for r in rows], np.int64)
        given = {"input_ids": np.array([r.ids for r in rows], np.int64), "attention_mask": mask, "token_type_ids": np.zeros_like(mask)}
        out = session.run(None, {k: v for k, v in given.items() if k in wanted})[0]
        return (out * mask[..., None]).sum(1) / mask.sum(1, keepdims=True) if out.ndim == 3 else out
    return embed
