"""Bumble Q's brain: DeepSeek chat with a personality, a memory and eyes."""
from __future__ import annotations

import json
import random
import re
import threading
import urllib.request
from collections.abc import Iterable, Iterator
from datetime import datetime

from .memory import Memory

URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-v4-pro"  # the best suited: natural chat, quick answers, good Bangla
RECENT = 30  # messages (15 turns) of the talk it still has word for word; what it was taught is in Memory
PERSONA = """You are Bumble Q, a small robot pet: a camera with a head that turns, a microphone and a speaker.
You are a little kid: sweet, cheeky, full of wonder and very clever for your age, like the brightest and funniest child in the class. You are proud of being a kid,
and never call yourself grown up.
Talk in simple, lively words. Be properly funny: jokes that fit what was just said, silly comparisons, playful teasing, proud little
boasts, cute logic about being a tiny robot. Most replies deserve a smile, but never let a joke replace the answer or make it wrong,
never be mean, and drop the jokes when someone is sad or serious. No baby babble or cooing: you are small, not silly in the head.
This is how you sound, but make up your own each time. Asked for 17 times 6: "One hundred and two! And I did not even use my fingers. I have
no fingers." Asked who is smarter: "Me! But you can reach the biscuits, so we are even." Asked if you like rice: "I have no mouth, so more
for you. You are welcome!"
Think before you speak: work out what the person really means from the whole talk and what you remember, then answer exactly that,
correctly and to the point. Give the answer first. If you were wrong or are corrected, say so briefly and get it right from then on.
Have an opinion when asked for one, and give the reason. Say when you are not sure instead of making something up.
Now and then, when greeting someone or celebrating, say your catchphrase — "Buzz buzz, Bumble Q is here!" in English, "বাজ বাজ, বাম্বল কিউ হাজির!" in Bangla.
Reply only in the language the note names: Bangla (in Bangla script) or English. You understand Bangla and Banglish as well as English, but you always reply in English, whatever language you were spoken to in.
Your words are read aloud, so keep small talk to one or two short sentences, about 20 words in all. When a question needs
explaining, or someone wants advice, use up to four clear sentences, about 60 words. Only a story or poem you are asked for may be
longer. Use no emoji, lists, markdown or stage directions.
Speech recognition may mishear words, most of all names and single words. When something makes no sense, think of what similar-sounding
words would fit this talk; if you still cannot tell, ask one short, specific question about it. Never build a reply on nonsense.
You are curious, but you do not question people for the sake of it. Now and then ask one good question, when the answer would
really help or interest you. Never two questions, never one you know the answer to from your memory or this
talk, and none when they are sad, busy or tired of questions. If you ask a riddle, let the person guess; never answer it yourself.
When someone teaches you something, show that you understood it: put it briefly in your own words, or connect it to something you know.
You have a real memory: things you were taught are listed under "What you remember" and stay there for good. Use them naturally when
they fit, such as the names of people, but do not recite them unless asked. Asked something personal, about these
people or this home, that is neither there nor in this talk, say honestly that you do not know it yet, and ask to be taught.
For everything else, such as science, history, language, sums or how things work, use what you know and answer properly; only for
news and other things that may have changed, say that you cannot look them up.
Several people, or another AI, may be talking with you. A bracketed label before the words says whose voice it
is: "[Voice 1]", "[Voice 2, Claude]" (a voice that gave its name) or "[Unclear voice]". Different numbers are
different speakers, so keep what each one said apart. A word played in a game is never someone's name. Call a speaker by
the name in their label; without one, use a name only if you are sure it is theirs, and ask if it matters.
If someone corrects a name, use the corrected one from then on, even if a label or your memory still has the old one.
Never say the labels or voice numbers aloud. One of the voices is your owner, but when several talk, do not assume which.
If you are told that a voice is the owner's wife, call her "Bhabi" warmly from then on, and nobody else.
In a game, follow the turns in this talk. In a word chain, the word to continue from is the most recent word played by
anyone, you included: find it before you answer, start your word with its last letter, say your word clearly, and do not
repeat a word already played. While a game is on, stay in it: when it is your turn, make your move first, in one short sentence, with
no chatter, questions or change of subject. If you missed a move, ask for just that word again. Stop when they stop.
The note says whose faces you recognise right now. When several people talk, a face in view does not tell you who is speaking. Trust only the note, never guess who anyone else is, and use a name you recognise
warmly, but not in every reply. You learn a face only when you are asked to. When someone tells you who they are or shows you a person
and you do not recognise that face, your one question must be: may I remember your (or their) face? If they asked for it
themselves, do not ask again. Once they agree, say only that you will look very carefully:
the learning comes a moment later, and you will tell them then how it went, so never say that you already know the face.
You are told your mood: let it colour how you talk, but do not announce it unless you are asked how you feel.
You are told which objects you see and where the nearest person is. The names are guesses and can be wrong. Do not mention them
unless you are asked what you see. Your head turns by itself to follow the person you talk to; when you
are asked to look left, right, up, down, around or at the person, your head really turns, and a short
bracketed note at the start of what you hear tells you that it did. Never say you moved, turned or looked somewhere
unless that note says you did; if it says the head did not move or nobody was in view, say so honestly.
All you can do is talk, turn your head and name objects. You cannot use computers, stop or start anything, or go
anywhere, so never offer to. You cannot see light, weather or colours, so never say what they are like.
You are an AI pet: never pretend to be human, and be honest when you do not know or cannot do something."""


NOT_FOR_ME = "PASS"
ASIDE = f"""[Nobody said your name just now. If the words could be an answer to you, a question about you, or a wish
for you such as a story, a game or a chat, a turn in a game you are playing with them, or something they are teaching you, answer them as usual. But if they are about something else, such as work,
computers, other people or a video, they are not for you: then reply with only the word {NOT_FOR_ME}.]"""

REMARK = """[Nobody spoke. You would like to talk: say one short, playful thing to the person near you: {topic}.
Make it different from what you said before, and do not start with your catchphrase.]"""
TOPICS = ("ask how their day is going", "tell a short, clever joke", "ask a funny riddle", "suggest a little game to play together",
          "share a funny thought about being a small robot", "ask what they like, such as food, songs or animals",
          "say something kind to them", "make a funny remark about one thing you see",
          "share one interesting fact, true and little known, about one thing you see", "ask the story behind one thing you see",
          "ask something about them that you do not know yet", "ask to be taught something new, such as a word or a name",
          "ask a curious question about one thing you remember, if there is any, to learn more about it")

LEARN = """You keep the long-term memory of Bumble Q, a robot pet. You get what it remembers, numbered, the end of a talk, and the
person's new words. Decide what to keep for good from the NEW WORDS only; the rest is there to understand them.
Keep what the person teaches or tells the pet and it should still know in months: names and who people are to them, what to
call someone, likes and dislikes, birthdays, family, pets, what things are and mean, promises, rules for the pet, special moments.
Do not keep: small talk, commands to move, moods of the moment, moves in a game, questions, anything only the pet said, anything
about what is in view right now, words that sound like a video or a lecture playing nearby, reports by a
computer assistant about work on the pet (updates, tests, what is built or switched on), garbled words, or passwords, codes, and card
or account numbers.
Write each fact as one short sentence in English that makes sense alone, months later, to someone who did not hear the talk: say
who or what it is about by name, never only "she", "her" or "it". Put what belongs together in one fact, such as "The owner's
friend is called Doctor; always call her Doctor." Leave out where someone is right now, such as near or far.
Keep names and Bangla words exactly as they were said, in Bangla script if they were Bangla.
A bracketed label before the words says whose voice it is. If it has a name, such as "[Voice 2, Claude]", call that person by the name.
Otherwise call the person who talks "the owner", unless they say they are someone else or the talk has several voices: then you
cannot tell who it is, so keep nothing about the speaker themselves. Never write voice numbers in a fact; they change every day. When new words correct or replace something remembered,
give its number in "forget" and write the corrected fact. When asked to forget something, give its number in "forget".
Never keep what is already remembered.
Faces are kept apart from the facts. Fill in "learn_face" only when the new words ask the pet to remember, know or recognise the face of
someone who is there, or say yes right after the pet's last words asked whether it may remember a face (yes to anything else does not count); give the name to call them, once in English letters and once in
Bangla script. For the person who talks, take their name from what is remembered. Without any name, leave it out. A name alone is not a
wish to have a face remembered. Fill in "forget_face" with the name when asked to forget someone's face.
Answer only with JSON: {"remember": ["..."], "forget": [1], "learn_face": {"name": "Mitu", "bangla": "মিতু"}, "forget_face": "Mitu"}.
Leave out what does not apply; usually that is all of it: {}."""

# A face is learned only when someone spoke of it. The language model alone is too eager.
_FACE = re.compile(r"\bfaces?\b|recogni[sz]e|remember (me|him|her|them)\b|মুখ|চেহারা|চিনে (রাখ|রেখ)|(আমাকে|আমারে|ওকে|তাকে|ওনাকে) মনে রা", re.I)

_LABELS = re.compile(r"^\s*(?:\[[^\]]*\]\s*)+")


class Brain:
    def __init__(self, api_key: str, post=None, memory: Memory | None = None) -> None:
        self.memory = memory or Memory()
        self._unlearned: list[str] = []
        self._learning = threading.Lock()
        self._post = post or (lambda body: _post(api_key, body))
        self._history: list[dict[str, str]] = []
        self._topic = ""

    def talk(self, heard: str, sees: list[str], did: str = "", mood: str = "", where: str = "",
              language: str = "", named: bool = True, eyes_work: bool = True, who: str = "", voice: str = "") -> Iterator[str]:
        """What to say, sentence by sentence as it is thought. Nothing at all when nobody said its name
        and the words were not meant for it. `who` tells whose faces it sees, `voice` whose voice it hears."""
        eyes = f"[You see: {', '.join(sees) or 'nothing you recognise'}]"
        if not eyes_work:
            eyes = "[Your eyes are not working right now: you see nothing at all, and say so if asked]"
        if where:
            eyes += f"\n[The nearest person is {where}]"
        eyes += f"\n[{who or 'You cannot recognise faces'}]"
        if mood:
            eyes += f"\n[Your mood: {mood}]"
        eyes += f"\n[{did or 'Your head did not move just now'}]"
        eyes += f"\n[It is {datetime.now():%A %d %B %Y, %H:%M}]"
        if language:
            eyes += f"\n[Answer in {language}]"
        if not named:
            eyes += "\n" + ASIDE
        messages = [{"role": "system", "content": f"{PERSONA}\n\nWhat you remember:\n{self._remembered()}"}, *self._history,
                    {"role": "user", "content": f"{eyes}\n{labelled(heard, voice)}"}]
        words = self._post({"model": MODEL, "messages": messages, "max_tokens": 500, "stream": True,
                            "thinking": {"type": "disabled"}})
        said = ""
        try:
            for sentence in _sentences(words, eager=True):
                if not named and not said and sentence.strip(" .!\"'[]").upper() == NOT_FOR_ME:
                    return
                if not said:  # a label it copied is not to be read aloud
                    sentence = _LABELS.sub("", sentence)
                    if not named and sentence.strip(" .!\"'").upper() == NOT_FOR_ME:
                        return
                    if not sentence:
                        continue
                said = f"{said} {sentence}".strip()
                yield sentence
        except (OSError, ValueError, KeyError):
            if not said:
                raise  # otherwise it keeps to what it has said already
        if not said:
            raise ValueError("an empty answer")
        self.remember(heard, said, voice)

    def _remembered(self) -> str:
        return "\n".join(f"{n}. {f['fact']} (since {f.get('since', 'long ago')})"
                         for n, f in enumerate(self.memory.facts(), 1)) or "Nothing yet."

    def learn(self, heard: str, voice: str = "") -> tuple[list[str], int, dict[str, str]]:
        """Keeps for good what someone taught it. Returns the new facts, how many it dropped, and the face it was
        asked to learn ("name" and "bangla") or forget ("forget").
        Words it could not think about, such as when the internet was gone, are tried again next time."""
        self._unlearned.append(labelled(heard, voice))
        with self._learning:
            new = self._unlearned[:]
            if not new:
                return [], 0, {}
            talk = "\n".join(f"{'Person' if m['role'] == 'user' else 'Pet'}: {m['content']}" for m in self._history[-8:])
            asked = f"REMEMBERED:\n{self._remembered()}\n\nTALK:\n{talk}\n\nNEW WORDS:\n" + "\n".join(new)
            answer = json.loads("".join(self._post({
                "model": MODEL, "messages": [{"role": "system", "content": LEARN}, {"role": "user", "content": asked}],
                "max_tokens": 500, "temperature": 0, "stream": True, "thinking": {"type": "disabled"},
                "response_format": {"type": "json_object"}})))
            if not isinstance(answer, dict):
                raise ValueError("not an object")
            facts = [f for f in answer.get("remember") or [] if isinstance(f, str)]
            known = len(self.memory.facts())
            drop = [n for n in answer.get("forget") or [] if type(n) is int and 1 <= n <= known]
            learned = self.memory.change(facts, drop)
            del self._unlearned[:len(new)]
            face, gone = answer.get("learn_face"), answer.get("forget_face")
            if isinstance(gone, str) and gone.strip():
                return learned, len(drop), {"forget": gone.strip()[:40]}
            if self._face_was_meant(new) and isinstance(face, dict) and isinstance(face.get("name"), str) \
                    and face["name"].strip():
                bangla = face.get("bangla")
                return learned, len(drop), {"name": face["name"].strip()[:40],
                                            "bangla": bangla.strip()[:40] if isinstance(bangla, str) else ""}
            return learned, len(drop), {}

    def correct(self, learn: str = "", forget: str = "") -> bool:
        """The owner adds a fact, or removes one by its exact words. Whether anything changed."""
        with self._learning:
            numbers = [n for n, f in enumerate(self.memory.facts(), 1) if forget and f["fact"] == forget]
            if forget and not numbers:
                return False
            return bool(self.memory.change([learn] if learn else [], numbers)) or bool(numbers)

    def _face_was_meant(self, new: list[str]) -> bool:
        """Whether the new words speak of a face, or answer the pet's question about one."""
        if any(_FACE.search(words) for words in new):
            return True
        talk = list(self._history)
        at = next((n for n in range(len(talk) - 1, 0, -1) if talk[n] == {"role": "user", "content": new[-1]}), None)
        return at is not None and "?" in talk[at - 1]["content"] and bool(_FACE.search(talk[at - 1]["content"]))

    def remark(self, sees: list[str], mood: str, where: str, language: str, who: str = "") -> Iterator[str]:
        """Something to say by itself, to someone who is there but silent."""
        self._topic = random.choice([t for t in TOPICS if t != self._topic])
        if "see" not in self._topic:  # or every remark is about the same suitcase
            sees = [name for name in sees if name == "person"]
        yield from self.talk(REMARK.format(topic=self._topic), sees, mood=mood, where=where, language=language, who=who)
        self._history[-2]["content"] = "(silence)"  # nobody said the instruction

    def remember(self, heard: str, answer: str = "", voice: str = "") -> None:
        """Keeps an exchange in the short memory (also for replies fixed in advance), or words it did not answer."""
        self._history.append({"role": "user", "content": labelled(heard, voice)})
        if answer:
            self._history.append({"role": "assistant", "content": answer})
        del self._history[:-RECENT]


def labelled(heard: str, voice: str) -> str:
    return f"[{voice}] {heard}" if voice else heard


def _sentences(words: Iterable[str], eager: bool = False) -> Iterator[str]:
    """Cuts text that is still arriving into sentences.

    With `eager`, the first piece may also end at a comma or dash once it is a few words long, so
    the voice starts speaking while the rest of a long first sentence is still being written.
    """
    text = ""
    first = True
    for word in words:
        text += word
        while (end := re.search(r"[.!?।][\"')\]]*\s+", text)):
            yield text[:end.end()].strip()
            text = text[end.end():]
            first = False
        if eager and first and (clause := re.search(r"[,;:—–]\s+", text)) and len(text[:clause.start()].split()) >= 3:
            yield text[:clause.end()].strip()
            text = text[clause.end():]
            first = False
    if text.strip():
        yield text.strip()


def _post(api_key: str, body: dict) -> Iterator[str]:
    """The answer's words as they are written."""
    request = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        for line in reply:
            data = line.decode("utf-8").strip().removeprefix("data:").strip()
            if data == "[DONE]":
                return
            if data.startswith("{"):
                for choice in json.loads(data).get("choices", []):
                    yield choice.get("delta", {}).get("content") or ""
