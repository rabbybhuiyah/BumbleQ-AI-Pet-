"""Moves the memories from before the new rules over to them.

    python -m pet.migrate            shows what would change, and changes nothing
    python -m pet.migrate --apply    makes a backup first, then does it (Bumble Q must be asleep)

Nothing is deleted. What looks like noise is quarantined, so its owner can still keep it on the dashboard for `quarantine_days`.
"""
from __future__ import annotations

import argparse
import copy
import ctypes
import json
import os
import shutil
import sys
from datetime import timedelta
from pathlib import Path

from . import rules as gate
from .memory import FILE, Memory, _clean, _id, _link, _replace, _seen
from .people import People

KEEP_TOO = ("pet-talks.json", "pet-people.json", "pet-memory-rules.json", "pet-events.sqlite")


def plan(memory: Memory, facts: list[dict]) -> tuple[list[dict], list[str]]:
    """The facts as they would be, in the same order, and a line for each one that gets another status. Running it again changes nothing."""
    facts, notes, now = copy.deepcopy(facts), [], gate.moment()
    people, rules = memory._people(facts), memory.rules
    done: list[dict] = []
    for number, fact in enumerate(facts, 1):
        if "status" in fact:
            done.append(fact)
            continue
        since = _seen(fact, first=True)
        since = now if since.year < 2000 else since
        named = memory._named(fact, people)
        if named.get("who"):
            fact["who"] = named["who"]
        _id(fact)
        fact.update(status="active", tier="long_term", confidence_score=rules.unknown_confidence, verified=False, hit_count=1,
                    created_at=gate.iso(since), last_seen_at=gate.iso(since), canonical_key=memory._key(fact, people), source_ids=[],
                    audit_payload=[])
        verdict, reason = gate.fact_gate(fact["fact"])
        if verdict != "keep" or _clean(fact) is None:
            fact.update(status="quarantined", review_reason=reason or "it may hold a secret",
                        expires_at=gate.iso(now + timedelta(days=rules.quarantine_days)))
            notes.append(f"QUARANTINE  {number}. {fact['fact']}  ({fact['review_reason']})")
        elif (same := memory._find_same(done, fact, people)) is not None and same.get("status") == "active":
            fact.update(status="merged", merged_into_id=_id(same))
            same["hit_count"] = same.get("hit_count", 1) + 1
            same["last_seen_at"] = max(same["last_seen_at"], fact["last_seen_at"])
            same["source_ids"] = same.get("source_ids", []) + [fact["id"]]
            notes.append(f"MERGE       {number}. {fact['fact']}  (into: {same['fact']})")
        else:
            slot, value = gate.slot_of(fact, people)
            for other in done:
                theirs = gate.slot_of(other, people)
                if slot and other.get("status") == "active" and theirs[0] == slot and gate.differ(value, theirs[1]):
                    _link(other, fact)
                    notes.append(f"CONFLICT    {number}. {fact['fact']}  (with: {other['fact']})")
        done.append(fact)
    return done, notes


def awake() -> bool:
    """Whether Bumble Q is running: it would write over the file."""
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel32.OpenMutexW(0x00100000, False, r"Local\BumbleQPet")
    if handle:
        kernel32.CloseHandle(ctypes.c_void_p(handle))
    return bool(handle)


def back_up(file: Path) -> Path:
    folder = file.with_name(f"{file.stem}-backup-{gate.moment():%Y-%m-%d-%H%M%S}")
    folder.mkdir()
    for one in (file, *(file.with_name(name) for name in KEEP_TOO)):
        if one.exists():
            shutil.copy2(one, folder / one.name)
    if (folder / file.name).read_bytes() != file.read_bytes():
        raise OSError("the backup is not the same as the memory")
    return folder


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Move Bumble Q's memories over to the new rules")
    p.add_argument("--file", type=Path, default=FILE)
    p.add_argument("--apply", action="store_true", help="really do it, after making a backup")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    people = People(args.file.with_name("pet-people.json"))
    memory = Memory(args.file, lambda: [(x["name"], x.get("bn", "")) for x in people.all()], people.owner,
                    rules=gate.load(args.file.with_name("pet-memory-rules.json")))
    before = memory._read()
    after, notes = plan(memory, before)
    print("\n".join(notes))
    count = {s: sum(f["status"] == s for f in after) for s in ("active", "quarantined", "merged", "superseded")}
    print(f"\n{len(before)} memories before, {len(after)} after: " + ", ".join(f"{n} {s}" for s, n in count.items()))
    if not args.apply:
        print("Nothing was changed. Add --apply to do it.")
        return 0
    if args.file == FILE and awake():
        print("Bumble Q is awake and would write over this. Close him first, then try again.")
        return 1
    print(f"Backup: {back_up(args.file)}")
    _replace(args.file, after)
    if json.loads(args.file.read_text(encoding="utf-8")) != after:
        print("The file does not hold what was written. Put the backup back.")
        return 1
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
