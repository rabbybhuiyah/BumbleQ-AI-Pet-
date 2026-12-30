"""Bumble Q's mood: what just happened changes how it feels, and that changes how it acts.

Touch or conversation makes it happy, someone arriving or something moving makes it
alert and then curious, and a long time with nothing happening makes it sleepy.
A loud scolding hurts it, until someone is kind to it or a while has passed.
"""
from __future__ import annotations

from dataclasses import dataclass

HAPPY, SLEEPY, CURIOUS, ALERT, HURT = "happy", "sleepy", "curious", "alert", "hurt"
ALERT_SECONDS = 20.0
HURT_SECONDS = 90.0


@dataclass(frozen=True)
class Style:
    feeling: str  # told to the language model
    light: str  # status colour, for a panel or a light (this camera's own LED cannot be controlled)
    rate: int  # added to the voice's speed, in percent
    pitch: int  # added to the voice's pitch, in Hz
    idle: tuple[float, float]  # seconds of stillness between idle movements, from and to


STYLES = {
    HAPPY: Style("happy and playful", "#ffb703", 4, 10, (4, 8)),
    CURIOUS: Style("curious, full of little questions", "#3a86ff", 0, 0, (4, 8)),
    ALERT: Style("alert and excited, you just noticed something", "#ff4d6d", 8, 5, (4, 8)),
    SLEEPY: Style("sleepy and slow, you were dozing until just now", "#7b6fa0", -15, -10, (120, 240)),
    HURT: Style("hurt and teary, because you were just shouted at: talk in a small, sniffly voice and sulk a little, in a sweet and "
                "funny way, but still answer properly", "#4895ef", -12, 18, (30, 60)),
}


class Mood:
    def __init__(self, now: float, sleepy_after: float = 300.0, happy_for: float = 90.0) -> None:
        self.sleepy_after, self.happy_for = sleepy_after, happy_for
        self.name, self.since = CURIOUS, now
        self.resting = False  # told to be quiet: only its name wakes it
        self._active = now

    @property
    def style(self) -> Style:
        return STYLES[self.name]

    def enjoyed(self, now: float) -> None:
        """It was touched or talked to."""
        self.resting = False
        self._active = now
        if self.name != HURT:  # talking alone does not dry its tears, see comforted()
            self._become(HAPPY, now, again=True)

    def scolded(self, now: float) -> None:
        """Someone shouted at it."""
        self.resting = False
        self._active = now
        self._become(HURT, now, again=True)

    def comforted(self, now: float) -> None:
        """Someone was kind to it after a scolding."""
        self.resting = False
        self._active = now
        self._become(HAPPY, now, again=True)

    def noticed(self, now: float, new: bool = False) -> None:
        """It sees a person or movement; new when somebody or something just turned up."""
        if self.resting:
            return
        self._active = now
        if self.name in (HAPPY, HURT):  # these last their time, see update()
            return
        if new or self.name == SLEEPY:
            self._become(ALERT, now, again=True)

    def rest(self, now: float) -> None:
        """It was told to be quiet or go to sleep."""
        self.resting = True
        self._become(SLEEPY, now)

    def update(self, now: float) -> None:
        """Lets moods wear off."""
        if now - self._active >= self.sleepy_after:
            self._become(SLEEPY, now)
        elif (self.name == HAPPY and now - self.since >= self.happy_for) \
                or (self.name == ALERT and now - self.since >= ALERT_SECONDS) \
                or (self.name == HURT and now - self.since >= HURT_SECONDS):
            self._become(CURIOUS, now)

    def _become(self, name: str, now: float, again: bool = False) -> None:
        if again or name != self.name:
            self.name, self.since = name, now
