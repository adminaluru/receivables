"""Password hash strength (P6-19): 12 or more outside the test suite, full strength in the scripts,
and a sign-in upgrades a hash made at a lower strength."""
import logging
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from tests.conftest import TEST_HASH_ROUNDS, login, make_user


@contextmanager
def strength(rounds: int | None) -> Iterator[None]:
    """New hashes get `rounds` (None: PASSWORD_HASH_ROUNDS, as outside tests) for the duration."""
    from app import security
    security.use_test_rounds(rounds)
    try:
        yield
    finally:
        security.use_test_rounds(TEST_HASH_ROUNDS)


def _stored_hash(email: str) -> str:
    from app.db import session_factory
    from app.models import User
    from app.tenancy import unscoped
    with session_factory()() as db, unscoped(db):
        return db.scalar(select(User.password_hash).where(User.email == email))


def test_the_default_strength_is_12(client: TestClient) -> None:
    from app.config import Settings
    from app.security import hash_password, rounds_of, verify_password
    assert Settings.model_fields["password_hash_rounds"].default == 12
    with strength(None):  # what the app does outside the test suite
        hashed = hash_password("a-password-1")
    assert rounds_of(hashed) == 12 and verify_password("a-password-1", hashed)


def test_the_app_refuses_to_start_below_12(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config
    from app.main import app
    monkeypatch.setenv("PASSWORD_HASH_ROUNDS", "11")
    config.get_settings.cache_clear()
    with pytest.raises(ValidationError, match="password_hash_rounds"):
        with TestClient(app):
            pass
    monkeypatch.setenv("PASSWORD_HASH_ROUNDS", "13")  # higher is fine
    config.get_settings.cache_clear()
    assert config.get_settings().password_hash_rounds == 13


def test_only_the_test_suite_may_lower_the_strength(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import security
    monkeypatch.delitem(sys.modules, "pytest")  # as if the app were running on its own
    with pytest.raises(RuntimeError, match="test suite only"):
        security.use_test_rounds(4)
    security.use_test_rounds(None)  # going back to the setting is always allowed
    monkeypatch.undo()
    security.use_test_rounds(TEST_HASH_ROUNDS)


def test_the_scripts_always_hash_at_full_strength(client: TestClient) -> None:
    from app.security import hash_password, rounds_of
    assert rounds_of(hash_password("a-password-1")) == TEST_HASH_ROUNDS            # the app, in tests
    assert rounds_of(hash_password("a-password-1", full_strength=True)) == 12      # seed, platform_admin, recover_owner


def test_sign_in_upgrades_a_weaker_hash(client: TestClient, admin_headers: dict) -> None:
    from app.security import rounds_of
    make_user(client, admin_headers, "u@x.com")
    assert rounds_of(_stored_hash("u@x.com")) == TEST_HASH_ROUNDS
    with strength(TEST_HASH_ROUNDS + 1):
        login(client, "u@x.com", "real-pass-12")
        assert rounds_of(_stored_hash("u@x.com")) == TEST_HASH_ROUNDS + 1      # upgraded on sign-in
        login(client, "u@x.com", "real-pass-12")                              # and the password still works
    login(client, "u@x.com", "real-pass-12")  # a stronger hash is never weakened again
    assert rounds_of(_stored_hash("u@x.com")) == TEST_HASH_ROUNDS + 1
    r = client.post("/api/auth/login", json={"email": "u@x.com", "password": "wrong-pass-12"})
    assert r.status_code == 401


BACKEND = Path(__file__).resolve().parents[1]


def test_no_app_or_script_code_uses_the_test_strength_switch() -> None:
    """use_test_rounds is for tests/ only. Outside tests it is refused at run time anyway (it checks that
    pytest is loaded: "pytest" in sys.modules), and this makes sure no code outside tests/ even names it,
    whether by import or by attribute (security.use_test_rounds)."""
    found = []
    for folder in ("app", "scripts", "evals"):
        for path in (BACKEND / folder).rglob("*.py"):
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#", 1)[0]  # comments may mention it
                if "use_test_rounds" in code and not re.match(r"\s*def use_test_rounds\(", code):
                    found.append(f"{path.relative_to(BACKEND)}:{n}: {line.strip()}")
    assert found == []


@contextmanager
def saving_hashes_fails(model: type) -> Iterator[None]:
    """Any flush that changes a `model` row's password_hash fails, as if the database refused the write."""
    def refuse(session: Session, _ctx: object, _instances: object) -> None:
        for obj in session.dirty:
            if isinstance(obj, model) and inspect(obj).attrs.password_hash.history.has_changes():
                raise RuntimeError("the database refused the write")
    event.listen(Session, "before_flush", refuse)
    try:
        yield
    finally:
        event.remove(Session, "before_flush", refuse)


def test_a_failed_upgrade_never_stops_the_sign_in(client: TestClient, admin_headers: dict,
                                                  caplog: pytest.LogCaptureFixture) -> None:
    from app.models import User
    from app.security import rounds_of
    make_user(client, admin_headers, "u@x.com")
    with strength(TEST_HASH_ROUNDS + 1):
        with saving_hashes_fails(User), caplog.at_level(logging.ERROR, logger="security"):
            r = client.post("/api/auth/login", json={"email": "u@x.com", "password": "real-pass-12"})
        assert r.status_code == 200, r.text                                   # signed in all the same
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
                          ).status_code == 200
        assert rounds_of(_stored_hash("u@x.com")) == TEST_HASH_ROUNDS          # nothing half-saved
        assert any("was not saved" in rec.getMessage() for rec in caplog.records)   # and it is logged
        login(client, "u@x.com", "real-pass-12")                               # the next sign-in tries again
        assert rounds_of(_stored_hash("u@x.com")) == TEST_HASH_ROUNDS + 1
