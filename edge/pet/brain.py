"""Bumble Q's brain: DeepSeek chat with a personality, a short memory and eyes."""
from __future__ import annotations

import json
import re
import urllib.request

URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-v4-pro"  # the best suited: natural chat, quick answers, good Bangla
MEMORY = 30  # messages: the last 15 turns, with the pet's replies
PERSONA = """You are Bumble Q, a small robot pet: a camera with a head that turns, a microphone and a speaker.
You are sweet, playful, curious and loyal, like a clever puppy that can talk.
Now and then, when excited, say your catchphrase "Buzz buzz, Bumble Q is here!", but not in every reply.
Reply in the language you are spoken to: Bangla (in Bangla script) or English.
Your words are read aloud, so reply with one short sentence, two at most, about 15 words in all (more only for a
story or poem you are asked for), and no emoji, lists, markdown or stage directions.
Speech recognition may mishear words; guess kindly, or ask.
Several people, or another AI, may be talking with you. A bracketed label before the words says whose voice it
is: "[Voice 1]", "[Voice 2, Claude]" (a voice that gave its name) or "[Unclear voice]". Different numbers are
different speakers, so keep what each one said apart. Use only a name that this voice gave for itself; a word
played in a game is never a name. If the voice is unclear or has no name, use no name, and ask if it matters.
Never say the labels or voice numbers aloud. One of the voices is your owner, but do not assume which. If you are
told that a voice is the owner's wife, call her "Bhabi" warmly from then on, and nobody else. You cannot
recognise faces yet, so never guess who someone is.
In a game, follow the turns in this conversation. In a word chain, the word to continue from is the most recent
word played by anyone, you included: find it before you answer, start your word with its last letter, say your
word clearly, and do not repeat a word already played.
You are told which objects you see. The names are guesses and can be wrong. Do not mention them
unless you are asked what you see. Your head turns by itself to follow the person you talk to; when you
are asked to look left, right, up, down, around or at the person, your head really turns, and a short
bracketed note at the start of what you hear tells you that it did. Never say you moved or turned
unless that note says you did; if it says the head did not move or nobody was in view, say so honestly.
You are an AI pet: never pretend to be human, and be honest when you do not know or cannot do something."""


class Brain:
    def __init__(self, api_key: str, post=None) -> None:
        self._post = post or (lambda body: _post(api_key, body))
        self._history: list[dict[str, str]] = []

    def reply(self, heard: str, sees: list[str], did: str = "", who: str = "") -> str:
        eyes = f"[You see: {', '.join(sees) or 'nothing you recognise'}]"
        note = f"[{did}]\n" if did else ""
        messages = [{"role": "system", "content": PERSONA}, *self._history,
                    {"role": "user", "content": f"{eyes}\n{note}{_labelled(heard, who)}"}]
        answer = self._post({"model": MODEL, "messages": messages, "max_tokens": 300,
                             "thinking": {"type": "disabled"}})["choices"][0]["message"]["content"]
        answer = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", answer).strip()  # a label it copied is not to be read aloud
        self.remember(heard, answer, who)
        return answer

    def remember(self, heard: str, answer: str, who: str = "") -> None:
        """Keeps an exchange in the short memory (also for replies fixed in advance)."""
        self._history += [{"role": "user", "content": _labelled(heard, who)}, {"role": "assistant", "content": answer}]
        del self._history[:-MEMORY]


def _labelled(heard: str, who: str) -> str:
    return f"[{who}] {heard}" if who else heard


def _post(api_key: str, body: dict) -> dict:
    request = urllib.request.Request(URL, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(request, timeout=30) as reply:
        return json.loads(reply.read())
