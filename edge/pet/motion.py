"""What was measured about how this camera moves, in edge/camera-measured.json (see pet.measure)."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "camera-measured.json"


@dataclass(frozen=True)
class Motion:
    glides: bool = False  # it obeys low speeds, and new speeds while it moves; until measured, it is not trusted to
    slowest: float = 0.1  # the lowest speed that moves it
    request_seconds: float = 0.15  # how long one request takes


def measured(file: Path = FILE) -> Motion:
    try:
        found = json.loads(file.read_text(encoding="utf-8"))["motion"]
        glides, slowest, request = found["glides"], float(found["slowest"]), float(found["request_seconds"])
        if type(glides) is bool and 0 < slowest <= 0.5 and 0 < request < 3 and math.isfinite(request):
            return Motion(glides, slowest, request)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return Motion()
