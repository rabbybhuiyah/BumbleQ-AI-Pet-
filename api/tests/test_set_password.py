import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from scripts.set_password import change

from tests.conftest import signup


def test_a_new_password_replaces_the_old_one_and_signs_everyone_out():
    c = signup("keeper@x-shop.com", "X")
    assert c.get("/auth/me").status_code == 200
    assert change(" Keeper@x-shop.com ", "a much better one")
    assert c.get("/auth/me").status_code == 401
    login = lambda password: TestClient(app).post("/auth/login", json={"email": "keeper@x-shop.com", "password": password}).status_code
    assert login("correct horse") == 401 and login("a much better one") == 200
    assert not change("nobody@x-shop.com", "a much better one")
    with pytest.raises(ValueError):
        change("keeper@x-shop.com", "short")


def test_the_demo_account_has_no_password_in_the_repository():
    seed = (Path(__file__).resolve().parents[1] / "scripts" / "seed_demo.py").read_text(encoding="utf-8")
    assert "token_urlsafe" in seed and not re.search(r"PASSWORD\s*=\s*[\"']", seed) and "demo-password" not in seed
