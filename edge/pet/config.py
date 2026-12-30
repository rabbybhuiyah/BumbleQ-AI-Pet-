"""Bumble Q's private settings, kept in edge/.env (never committed).

Run `python -m pet.config` to save them; what you type stays hidden.
"""
from __future__ import annotations

import getpass
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
FIELDS = {"DEEPSEEK_API_KEY": "DeepSeek API key", "RV_DEVICE_TOKEN": "Dashboard device token (rvd_...)",
          "ELEVENLABS_API_KEY": "ElevenLabs API key (Bumble Q's other voice)"}


def load(path: Path = ENV_FILE) -> dict[str, str]:
    if not path.exists():
        return {}
    pairs = (line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
             if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip() for k, v in pairs}


def save(values: dict[str, str], path: Path = ENV_FILE) -> None:
    path.write_text("".join(f"{k}={v}\n" for k, v in {**load(path), **values}.items()), encoding="utf-8")


if __name__ == "__main__":
    known = load()
    for field, label in FIELDS.items():
        hint = " [Enter keeps the saved one]" if known.get(field) else ""
        value = getpass.getpass(f"Paste your {label}{hint}, then press Enter (nothing will show): ").strip()
        if value:
            save({field: value})
    missing = [label for field, label in FIELDS.items() if not load().get(field)]
    print(f"Still missing: {', '.join(missing)}" if missing else "Saved. Bumble Q is ready to start.")
