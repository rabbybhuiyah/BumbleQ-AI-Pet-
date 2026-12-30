"""Changes the password of an account. What you type stays hidden, and every browser that was signed in must sign in again.

    docker compose exec api python -m scripts.set_password demo@retail-vision.dev
"""
from __future__ import annotations

import getpass
import sys

from sqlalchemy import delete, select

from app.db import SessionLocal
from app.models import User, UserSession
from app.security import hash_password

SHORTEST = 8


def change(email: str, password: str) -> bool:
    """Whether there is such an account."""
    if len(password) < SHORTEST:
        raise ValueError(f"Use at least {SHORTEST} characters.")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            return False
        user.password_hash = hash_password(password)
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        db.commit()
        return True


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    password = getpass.getpass("New password (nothing will show): ")
    if password != getpass.getpass("The same again: "):
        print("They are not the same, so nothing was changed.")
        return 1
    try:
        done = change(sys.argv[1], password)
    except ValueError as exc:
        print(exc)
        return 1
    print("The password is changed." if done else "There is no account with that name.")
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
