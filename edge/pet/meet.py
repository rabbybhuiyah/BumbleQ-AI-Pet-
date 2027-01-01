"""How Bumble Q gets to know somebody new: their name, whether it heard that right, and whether it may remember them.

Only an answer to its own question counts as a name, and nothing is kept without a yes.
"""
from __future__ import annotations

import re

from .ears import called

WAITS = 25.0  # seconds it waits for an answer to each question
NAME, RIGHT, KEEP, GROWN_UP = "name", "right", "keep", "grown-up"

_YES = re.compile(r"\b(?:yes|yeah|yep|yup|sure|of course|correct|right|exactly|you (?:may|can)|go ahead|okay|ok|no problem|why not)\b"
                  r"|হ্যাঁ|হ্যা(?!ল)|জি(?!\w)|জ্বি|ঠিক|অবশ্যই|পারো|পারেন|রাখো|রাখেন|আচ্ছা", re.I)
_NO = re.compile(r"\b(?:no|nope|nah|not|don'?t|never|wrong|incorrect)\b|(?<![\u0980-\u09ff])(?:না|নাহ|ভুল|নয়|না+)(?![\u0980-\u09ff])", re.I)
_NO_PROBLEM = re.compile(r"\bno problem\b|\bwhy not\b|\bdon'?t mind\b", re.I)
_CHILD = re.compile(r"\bi(?:'m| am) (?:only |just )?(?:[3-9]|1[0-7]|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b(?! (?:minutes|hours|days))"
                    r"|\bi(?:'m| am) (?:just |only )?(?:a |still a )?(?:kid|child|little (?:girl|boy|kid))\b"
                    r"|\b(?:he|she)(?:'s| is) (?:just |only |still )?a (?:kid|child|baby|little (?:girl|boy))\b"
                    r"|আমি (?:তো )?(?:ছোট|বাচ্চা)|আমার বয়স (?:[৩-৯]|১[০-৭]|[3-9]|1[0-7])(?![০-৯0-9])", re.I)
_GROWN = re.compile(r"\b(?:i(?:'m| am) (?:his|her|the|a|an|your)?\s*(?:mother|father|mom|mum|dad|parent|uncle|aunt|grown-?up|adult))\b"
                    r"|আমি (?:ওর|তার) (?:মা|বাবা|আব্বু|আম্মু|চাচা|মামা|খালা|ফুপু)", re.I)

# What comes before a name, and after it, in an answer to "what is your name?".
_BEFORE = re.compile(
    r"^(?:(?:oh|hey|hi|hello|well|um+|uh+|yes|no|nope|okay|ok|sorry|and|it'?s not \S+|not \S+)\W+)*"
    r"(?:my (?:real |full )?name(?: is|'s|’s)|name(?: is|'s)|i(?: am|'m|’m)|this is|it(?: is|'s|’s)|that(?:'s| is)|(?:you can |just |please )*call me"
    r"|(?:they|people|everyone) calls? me|the name(?: is|'s))?\s*", re.I)
_BEFORE_BN = re.compile(r"^(?:(?:হ্যালো|হাই|না|নাহ|জি|আচ্ছা|ও|হুম)[\s,।!]+)*(?:আমার নাম(?: হলো| হচ্ছে| হল)?|আমি(?: হলাম)?|আমাকে|আমারে|নাম(?: হলো)?|এটা)?\s*")
_AFTER_BN = re.compile(r"\s*(?:বলে (?:ডাকো|ডাকতে পারো|ডাকবে|ডাকেন)|ডাকো|ডাকবে|বলো|বলতে পারো|নামে ডাকো)\s*$")
_WORD_EN = re.compile(r"^[A-Za-z][A-Za-z'’.-]{1,19}$")
_WORD_BN = re.compile(r"^[\u0980-\u09ff]{2,16}$")
_NOT_NAMES = set("""a an the i you he she it we they me my your his her nobody nothing none somebody someone what who why how when where which
 yes no yeah yep nope ok okay sure please thanks thank sorry hello hi hey bye stop wait listen look come go here there now later fine good great bad
 busy tired hungry angry happy sad sleepy sick home back done ready not just only very really so too also maybe tell guess secret name again well
 bumble robot dog puppy human person man woman boy girl kid child friend doctor working talking going coming looking sitting trying making leaving
 bangladeshi bengali muslim hindu from in on at with to of and or but is am are was were do does did can will would should""".split())
_NOT_NAMES_BN = set("""কি কী কে কেন কোথায় জানো জানেন বলো বলতে মনে না হ্যাঁ জি আমি তুমি আপনি সে ও এই ওই আছি আছে নেই ভালো খারাপ এখন পরে আসছি যাই যাচ্ছি
 খাব খাই করি করছি বাসায় ঘরে মানুষ রোবট বাচ্চা ছোট বড় বলব না বলবো কেউ আচ্ছা থামো চুপ একটু হবে হয় তো তোমার আমার নাম ঠিক কিছু""".split())


def name_in(answer: str) -> str | None:
    """The name in an answer to "what is your name?", or None. "Rabby", "I am Rabby" and "call me Rabby" all do."""
    sentences = [s.strip(" ,\"'") for s in re.findall(r"[^.!?।]+[.!?।]?", answer)]
    for sentence in sentences:
        if sentence.endswith("?"):
            continue
        sentence = sentence.rstrip(".!।").strip()
        sentence = re.sub(r"[,\s]+(?:not|and you|what'?s yours|by the way)\b.*$", "", sentence, flags=re.I)
        if re.search(r"[\u0980-\u09ff]", sentence):
            left = _AFTER_BN.sub("", _BEFORE_BN.sub("", sentence)).strip(" ,")
            words = left.split()
            good = [w for w in words if _WORD_BN.match(w)] == words and not any(w in _NOT_NAMES_BN for w in words)
        else:
            left = _BEFORE.sub("", sentence).strip(" ,")
            words = left.split()
            good = all(_WORD_EN.match(w) and w.lower() not in _NOT_NAMES for w in words)
            words = [w[:1].upper() + w[1:] for w in words]
        if words and len(words) <= 2 and good and not called(left):
            return " ".join(words)
    return None


def said_yes(text: str) -> bool | None:
    """True for a yes, False for a no, None for neither."""
    if _NO.search(text) and not _NO_PROBLEM.search(text):
        return False
    return True if _YES.search(text) else None


def child(text: str) -> bool:
    return bool(_CHILD.search(text))


LINES = {
    "ask": ("Hi! I am Bumble Q. What is your name?", "Hello, new person! I am Bumble Q. What is your name?",
            "Ooh, a new face! I am Bumble Q. What is your name?"),
    RIGHT: ("{}, did I get that right?", "{}! Did I say it right?"),
    "again": ("Oh, my ears! What is it, then?", "Oops! Say it once more for me, please."),
    KEEP: ("Nice to meet you, {}! May I remember your face and voice? If you are a kid, a grown-up has to say yes.",),
    GROWN_UP: ("Kids need a grown-up for that! Can a grown-up say yes for {}?",),
    "kept": ("Yay! Look at me, {}, and hold still. I am learning you now!",),
    "not kept": ("Okay! I will call you {} today and then forget it. Pinky promise. I have no pinky.",),
}


class Meeting:
    """One conversation to get to know one person. Give it what they say; it tells what to say and do next."""

    def __init__(self, now: float) -> None:
        self.step, self.name, self.voice = NAME, "", ""
        self._until, self._tries, self._child = now + WAITS, 0, False

    def over(self, now: float) -> bool:
        return now > self._until

    def hears(self, text: str, voice: str, unclear: bool, now: float) -> tuple[str, str] | None:
        """(which line to say, what to do), or None when it was not an answer. What to do is "", "use" the name for
        this visit, "keep" it for good, or "stop"."""
        if self.voice and not unclear and voice != self.voice and self.step != GROWN_UP:
            return None  # somebody else is talking: nobody answers for another person
        self._child = self._child or child(text)
        answer = said_yes(text)
        found = None
        if self.step == NAME:
            found = name_in(text)
            if found is None:
                self._tries += 1
                if answer is False or self._tries > 1:
                    self._until = float("-inf")
                return None
            return self._heard_name(found, voice, unclear, now)
        if self.step == RIGHT:
            if answer:
                self.step, self._until = (GROWN_UP if self._child else KEEP), now + WAITS
                return self.step, "use"
            found = name_in(text)
            if found and found != self.name:
                return self._heard_name(found, voice, unclear, now)
            if answer is False:
                self.step, self._until = NAME, now + WAITS
                self._tries += 1
                if self._tries > 2:
                    self._until = float("-inf")
                    return None
                return "again", ""
            return None
        if self.step == KEEP and self._child:
            self.step, self._until = GROWN_UP, now + WAITS
            return GROWN_UP, ""
        if self.step == GROWN_UP and answer and not _GROWN.search(text) and (unclear or voice == self.voice):
            return None  # the child itself, or nobody can tell: that is not a grown-up's yes
        if answer is None:
            return None
        self._until = float("-inf")
        return ("kept", "keep") if answer else ("not kept", "stop")

    def _heard_name(self, name: str, voice: str, unclear: bool, now: float) -> tuple[str, str]:
        self.name, self.step, self._until = name, RIGHT, now + WAITS
        if not unclear:
            self.voice = voice
        return RIGHT, ""
