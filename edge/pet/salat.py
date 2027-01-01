"""The five daily prayers, to remind 5 minutes before each. Times are fetched once a day for a city
(Aladhan), cached in edge/salat.json, and compared against this computer's clock — so the clock must
be on the right local time.
"""
from __future__ import annotations

import json
import logging
import os
import ssl
import threading
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "salat.json"
PRAYERS = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")
OFFSET = 5 * 60  # remind this many seconds before the prayer


def _fetch(city: str, country: str, method: int) -> dict[str, str]:
    url = ("https://api.aladhan.com/v1/timingsByCity?"
           f"city={urllib.parse.quote(city)}&country={urllib.parse.quote(country)}&method={method}")
    try:
        import certifi

        context = ssl.create_default_context(cafile=certifi.where())  # the Windows store can miss CAs
    except Exception:
        context = ssl.create_default_context()
    with urllib.request.urlopen(url, timeout=15, context=context) as reply:
        data = json.loads(reply.read())
    timings = data["data"]["timings"]
    return {p: timings[p] for p in PRAYERS}


class Salat:
    """Prayer times for today, fetched once a day; `due` names the prayer beginning within 5 minutes."""

    def __init__(self, file: Path = FILE, city: str = "Dhaka", country: str = "Bangladesh", method: int = 1) -> None:
        self._file, self._city, self._country, self._method = file, city, country, method
        self._lock = threading.Lock()

    def read(self) -> dict:
        try:
            data = json.loads(self._file.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _times(self) -> dict[str, str]:
        """Today's cached times, or {} until refresh() has fetched them."""
        data = self.read()
        if data.get("date") != date.today().isoformat():
            return {}
        return {p: data.get(p, "") for p in PRAYERS}

    def refresh(self) -> None:
        """Fetches today's times from Aladhan and caches them. Called in a thread at start-up and daily."""
        with self._lock:
            try:
                times = _fetch(self._city, self._country, self._method)
            except Exception as exc:
                log.warning("could not fetch prayer times: %s", type(exc).__name__)
                return
            data = {"date": date.today().isoformat(), **times}
            part = self._file.with_suffix(".part")
            part.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(part, self._file)

    def due(self, now: datetime) -> str:
        """The prayer whose time is within the next OFFSET seconds and not yet announced, or \"\"."""
        times = self._times()
        if not times:
            return ""
        hhmm = _minutes(now.strftime("%H:%M"))
        for name in PRAYERS:
            at = _minutes(times.get(name, ""))
            if not at:
                continue
            if at - OFFSET // 60 <= hhmm < at and self.read().get("said") != date.today().isoformat() + name:
                return name
        return ""

    def done(self, name: str) -> None:
        with self._lock:
            data = self.read()
            data["said"] = date.today().isoformat() + name
            part = self._file.with_suffix(".part")
            part.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(part, self._file)


def _minutes(hhmm: str) -> int:
    try:
        h, m = hhmm.split(":")
        return int(h) * 60 + int(m)
    except (ValueError, AttributeError):
        return 0
