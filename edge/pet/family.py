"""The people who are special to this one pet. They are private, so they live in a file of their own that git ignores.

Copy pet-family.example.json to pet-family.json, write your own people in it, and start Bumble Q again:

    "about"   is added to its character, in the same words as PERSONA in brain.py
    "hellos"  are greetings of their own: "names" as they are known to it, and what to "say"
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parent.parent / "pet-family.json"


@dataclass(frozen=True)
class Family:
    about: str = ""
    hellos: dict[str, str] = field(default_factory=dict)  # a name in small letters, and its greeting

    def hello(self, name: str) -> str | None:
        return self.hellos.get(name.casefold())


def load(file: Path = FILE) -> Family:
    """A missing file means nobody is special. A broken one must not keep the pet from waking up."""
    try:
        given = json.loads(file.read_text(encoding="utf-8-sig"))
        about = given.get("about", "")
        about = "\n".join(about) if isinstance(about, list) else str(about)
        return Family(about.strip(), {str(name).casefold(): str(hello["say"]) for hello in given.get("hellos", []) for name in hello["names"]})
    except FileNotFoundError:
        return Family()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("pet-family.json cannot be used: %s", type(exc).__name__)
        return Family()


NOW = load()
