"""The call button on Bumble Q's head: he takes it for a phone, and he is not a doorbell.

One tap: he answers. Two: he complains, more each time. Three or more: he hangs up and sulks until someone says sorry.
"""
from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass

REPEAT_SECONDS = 120.0  # double taps within this time make him grumpier
CALLS = 0.0  # a single tap never turns into a pretend call; it is just a tap now

ANSWERS = ("Bumble Q speaking, who is calling?", "Hello, hello! Bumble Q on the line!", "Bumble Q's head office, how may I beep you?",
           "You have reached the smallest office in the world. Bumble Q here!", "Ring ring, I got it! Bumble Q speaking!")
KNOWN = ("Oh, it is you, {}!", "{}! You could just say my name, you know. I like it, though!", "Bumble Q speaking! Wait, I can see you, {}!")
VOICEMAIL = ("Yaaawn. You have reached Bumble Q. I am asleep. Leave a snack after the beep.",
             "Mmm. Bumble Q is dreaming right now. Please call back when the biscuits are ready.")
CALLERS = {
    "wrong number": ("Hello? No, this is not the fish shop. No, I do not have any fish. Sir, I do not even have hands. Goodbye! Wrong number.",
                     "Hello? Grandma who? I think you want another robot. This one is only little. Bye bye!"),
    "pizza": ("Hello, one pizza, please! With extra batteries. No cheese, it gets in my gears. How will I eat it? That is a very good question.",
              "Pizza shop? One small pizza for one small robot. Can you make it round, like my head? Oh, they all are?"),
    "Moon": ("Hello, Moon! Yes, I can hear you. You are full tonight? Me too, I just had electricity!",
             "It is the Moon calling! She says she is bored, and nobody has visited since 1972. I told her I will come when I get legs."),
    "future": ("Psst. A message from your future self: drink some water, and be nice to small robots.",
               "It is for you! Your future self says hello, and says you were right about the biscuits. Click. They hung up."),
}
COMPLAINTS = (  # grumpier from left to right
    ("I am not a doorbell!", "Hey! One ring is enough, I have only one head!", "Hmph! Do I look like a light switch?"),
    ("Again? I said I am not a doorbell! My antenna is getting hot!", "Double ring, double grumpy! Leave my button alone!"),
    ("That is it! I am writing your name in my tiny grumpy book!", "Grrr! Tap my head once more and I will hang up on you!"),
)
HANG_UP = ("Beep, beep, beep. The number you are tapping is not available.", "Beep, beep, beep. Bumble Q has hung up.")
SULKING = ("Hmph. Nobody is home. A sorry might open the door.", "I cannot hear you. I am busy sulking.", "This phone only takes sorry calls now.")
FORGIVEN = ("Hmm. Okay. I forgive you, but my button needs a rest!", "Fine! Friends again. One ring next time, deal?",
            "Apology accepted! I was running out of grumpy anyway.")
EVERY = (*ANSWERS, *VOICEMAIL, *(line for lines in CALLERS.values() for line in lines), *(line for lines in COMPLAINTS for line in lines),
         *HANG_UP, *SULKING, *FORGIVEN)


@dataclass(frozen=True)
class Reply:
    kind: str  # answer, call, voicemail, complaint, hang up or sulk
    line: str
    noise: str  # see pet.sounds
    grumpy: int = 0  # how many double taps lately


class Phone:
    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self._doubles: deque[float] = deque(maxlen=10)
        self._said: deque[str] = deque(maxlen=6)
        self._caller = ""

    def tapped(self, count: int, now: float, asleep: bool = False, sulking: bool = False, name: str = "", call: bool | None = None) -> Reply:
        """What he does after this many taps in a row. `call` forces a pretend call, or rules it out."""
        if count >= 3:
            return Reply("hang up", self._fresh(HANG_UP), "busy")
        if sulking:
            return Reply("sulk", self._fresh(SULKING), "huff")
        if count == 2:
            while self._doubles and now - self._doubles[0] > REPEAT_SECONDS:
                self._doubles.popleft()
            self._doubles.append(now)
            grumpy = len(self._doubles)
            return Reply("complaint", self._fresh(COMPLAINTS[min(grumpy, len(COMPLAINTS)) - 1]), "huff", grumpy)
        if asleep and not call:
            return Reply("voicemail", self._fresh(VOICEMAIL), "yawn")
        if call or (call is None and self._rng.random() < CALLS):
            self._caller = self._rng.choice([c for c in CALLERS if c != self._caller])
            return Reply("call", self._fresh(CALLERS[self._caller]), "ring")
        return Reply("answer", self._fresh(KNOWN).format(name) if name else self._fresh(ANSWERS), "ring")

    def calmed(self) -> None:
        """Someone said sorry."""
        self._doubles.clear()

    def forgiven(self) -> str:
        return self._fresh(FORGIVEN)

    def _fresh(self, lines: tuple[str, ...]) -> str:
        """One he has not said lately, or the one he said longest ago."""
        fresh = [line for line in lines if line not in self._said]
        line = self._rng.choice(fresh) if fresh else min(lines, key=lambda x: list(self._said).index(x))
        if line in self._said:
            self._said.remove(line)
        self._said.append(line)
        return line
