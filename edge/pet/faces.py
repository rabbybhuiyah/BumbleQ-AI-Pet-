"""Whose face Bumble Q knows. Everything happens on this computer: no picture is saved or sent, only a
list of numbers for each face it was asked to remember.

    python -m pet.faces     once, to fetch the two face models (39 MB)
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import urllib.request
from collections import deque
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger("pet")
FILE = Path(__file__).resolve().parents[1] / "pet-faces.json"
MODELS = Path(__file__).resolve().parents[1] / "pet-models"
SOURCE = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
FINDER, KNOWER = "face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx"
FILES = {  # name: (folder, SHA-256)
    FINDER: ("face_detection_yunet", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
    KNOWER: ("face_recognition_sface", "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"),
}
SURE_FACE = 0.8  # below this it may not be a face at all
SMALLEST = 45  # pixels; a smaller face has too little in it to know someone by
SAME = 0.42  # likeness of two pictures of one person; the makers of the model use 0.363
CLEARLY = 0.06  # how much better the best match must be than the next person
ENOUGH = 5  # good looks needed to learn a face
STEADY = 0.5  # likeness of those looks to each other
ODD = 2  # looks that may differ, such as a blurred one; more, and it may be somebody else
MOST = 15  # looks kept for each person
FRESH = 4.0  # seconds a look counts
VISIT_SECONDS = 3600.0  # it does not ask the same stranger again within this time
ODDLY_ALIKE = 0.3  # likeness above which a stranger may be one it has asked already; rather not ask twice


class Eyes:
    """Finds faces in a picture and turns each into numbers that are alike for the same person."""

    def __init__(self, folder: Path = MODELS) -> None:
        self._find = cv2.FaceDetectorYN.create(str(folder / FINDER), "", (320, 320), SURE_FACE)
        self._know = cv2.FaceRecognizerSF.create(str(folder / KNOWER), "")
        self._lock = threading.Lock()  # the models cannot be used by two threads at once

    def __call__(self, picture: np.ndarray) -> list[tuple[float, np.ndarray]]:
        """Each face that is big enough: where its middle is (0..1 from the left), and its numbers."""
        height, width = picture.shape[:2]
        with self._lock:
            self._find.setInputSize((width, height))
            found = self._find.detect(picture)[1]
            faces = []
            for face in found if found is not None else []:
                if min(face[2], face[3]) >= SMALLEST:
                    numbers = self._know.feature(self._know.alignCrop(picture, face)).ravel()
                    faces.append((float((face[0] + face[2] / 2) / width), numbers / np.linalg.norm(numbers)))
        return sorted(faces, key=lambda f: f[0])


class Faces:
    """Remembers faces it is asked to, and says whose it sees."""

    def __init__(self, photo: Callable[[], bytes | None], eyes: Callable | None = None, file: Path = FILE) -> None:
        self._photo, self._eyes, self._file = photo, eyes, file
        self._people: list[dict] = self._load()
        self._looks: deque[tuple[float, list[str]]] = deque(maxlen=3)  # when, names from the left, "" if unknown
        self._last: bytes | None = None
        self._learning = False
        self._unknown: list[np.ndarray] = []  # the faces it did not know in its last look
        self._asked: deque[tuple[float, np.ndarray]] = deque(maxlen=20)  # strangers it has asked for their name this visit

    @property
    def works(self) -> bool:
        return self._eyes is not None

    @property
    def knows_anyone(self) -> bool:
        return self.works and bool(self._people)

    def watch(self) -> None:
        """Keeps looking, in the background."""
        def run() -> None:
            while True:
                time.sleep(1.0)
                try:
                    if not self._learning:
                        self.look()  # always look: an unknown face must be noticed too, not only friends
                except Exception as exc:  # a strange picture must not blind it for good
                    log.warning("could not look at faces: %s", type(exc).__name__)

        threading.Thread(target=run, daemon=True).start()

    def _load(self) -> list[dict]:
        try:
            people = json.loads(self._file.read_text(encoding="utf-8"))
            return [{"name": str(p["name"]), "bn": str(p["bn"]), "looks": np.array(p["looks"], np.float32).reshape(-1, 128)}
                    for p in people]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("the file with faces cannot be read, so it is set aside")
            os.replace(self._file, self._file.with_suffix(".broken.json"))
            return []

    def _save(self) -> None:
        part = self._file.with_suffix(".part")
        part.write_text(json.dumps([{**p, "looks": p["looks"].round(5).tolist()} for p in self._people],
                                   ensure_ascii=False), encoding="utf-8")
        os.replace(part, self._file)

    def _see(self) -> list[tuple[float, np.ndarray]] | None:
        """The faces in a picture it has not looked at before, or None without one."""
        data = self._photo()
        if data is None or data is self._last or self._eyes is None:
            return None
        self._last = data
        picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        return None if picture is None else self._eyes(picture)

    def _name(self, numbers: np.ndarray) -> str:
        likeness = sorted(((float(np.sort(p["looks"] @ numbers)[-3:].mean()), p["name"]) for p in self._people), reverse=True)
        if not likeness or likeness[0][0] < SAME or (len(likeness) > 1 and likeness[0][0] - likeness[1][0] < CLEARLY):
            return ""
        return likeness[0][1]

    def look(self) -> None:
        """One look at who is there; about once a second is enough."""
        faces = self._see()
        if faces is not None:
            names = [self._name(numbers) for _, numbers in faces]
            self._unknown = [numbers for name, (_, numbers) in zip(names, faces) if not name]
            self._looks.append((time.monotonic(), names))

    def who(self) -> list[tuple[str, str]]:
        """The people it is sure about, as (name, name in Bangla script): seen in two of its last three looks."""
        looks = [names for when, names in list(self._looks) if time.monotonic() - when <= FRESH]
        return [(p["name"], p["bn"]) for p in self._people if sum(p["name"] in names for names in looks) >= 2]

    def known(self) -> list[tuple[str, str]]:
        """Everyone whose face it remembers, as (name, name in Bangla script)."""
        return [(p["name"], p["bn"]) for p in self._people]

    def strangers(self) -> int:
        """How many faces it saw but does not know, in its last look."""
        looks = list(self._looks)
        return looks[-1][1].count("") if looks and time.monotonic() - looks[-1][0] <= FRESH else 0

    def unasked(self) -> int:
        """How many of the strangers in view it has not asked for their name during this visit."""
        now = time.monotonic()
        while self._asked and now - self._asked[0][0] > VISIT_SECONDS:
            self._asked.popleft()
        if not self.strangers():
            return 0
        return sum(all(float(face @ asked) < ODDLY_ALIKE for _, asked in self._asked) for face in self._unknown)

    def ask_one(self) -> None:
        """Notes that one of them is being asked now."""
        for face in self._unknown:
            if all(float(face @ asked) < ODDLY_ALIKE for _, asked in self._asked):
                self._asked.append((time.monotonic(), face))
                return

    def learn(self, name: str, bangla: str = "", seconds: float = 8.0) -> str:
        """Learns the one face in view. Returns "learned", "nobody", "many", "blurry" or, when the face
        is already known by another name, that name."""
        self._learning = True
        try:
            return self._learn(name, bangla, seconds)
        finally:
            self._learning = False

    def _learn(self, name: str, bangla: str, seconds: float) -> str:
        looks, alike, crowds, until = [], [], 0, time.monotonic() + seconds
        while time.monotonic() < until and len(alike) < ENOUGH:
            faces = self._see()
            if faces and len(faces) == 1:
                looks.append(faces[0][1])
                alike = _alike(looks)
            crowds += bool(faces and len(faces) > 1)
            time.sleep(0.4)
        if crowds > len(looks):
            return "many"
        if len(alike) < ENOUGH or len(looks) - len(alike) > ODD:
            return "blurry" if looks else "nobody"
        looks = np.array(alike, np.float32)
        # The same name may be spelled differently in English letters, such as Rabby and Rabbi.
        person = next((p for p in self._people if p["name"].casefold() == name.casefold() or (bangla and p["bn"] == bangla)), None)
        known = {self._name(numbers) for numbers in looks} - {"", person["name"] if person else name}
        if known:
            return known.pop()
        if person is None:
            self._people.append({"name": name, "bn": bangla or name, "looks": looks})
        else:
            person["looks"] = np.concatenate((person["looks"], looks))[-MOST:]
        self._save()
        return "learned"

    def forget(self, name: str) -> bool:
        kept = [p for p in self._people if name.casefold() not in (p["name"].casefold(), p["bn"].casefold())]
        gone = len(kept) < len(self._people)
        if gone:
            self._people = kept
            self._looks.clear()
            self._save()
        return gone


def _alike(looks: list[np.ndarray]) -> list[np.ndarray]:
    """The largest group of looks that are all like one of them."""
    same = np.array(looks) @ np.array(looks).T >= STEADY
    return [look for look, one in zip(looks, same[same.sum(axis=1).argmax()]) if one]


def ready(folder: Path = MODELS) -> bool:
    return all((folder / name).is_file() for name in FILES)


def fetch(folder: Path = MODELS) -> None:
    """Downloads the models and keeps them only if they are exactly the published ones."""
    folder.mkdir(exist_ok=True)
    for name, (where, checksum) in FILES.items():
        if (folder / name).is_file():
            continue
        with urllib.request.urlopen(f"{SOURCE}{where}/{name}", timeout=60) as reply:
            data = reply.read()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise RuntimeError(f"{name} is not the published file, so it was not kept")
        (folder / name).write_bytes(data)
        print(f"{name}: {len(data) / 1e6:.1f} MB")


if __name__ == "__main__":
    fetch()
