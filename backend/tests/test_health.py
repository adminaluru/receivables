"""/healthz (the process answers) and /readyz (database reachable on the app login, schema at the
latest migration). Public: no sign-in, and no details of what went wrong."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine


def test_healthz_answers_without_sign_in(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_readyz_is_ready_once_migrated(client: TestClient) -> None:
    r = client.get("/readyz")
    assert r.status_code == 200 and r.json() == {"status": "ready"}


def test_readyz_names_pending_migrations(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers import health
    monkeypatch.setattr(health, "head_revision", lambda: "9999_not_applied")
    r = client.get("/readyz")
    assert r.status_code == 503 and r.json() == {"status": "not ready", "problem": "migrations"}
    assert "9999" not in r.text


def test_readyz_names_an_unreachable_database(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import db
    nowhere = create_engine("postgresql+pg8000://nobody:secret@127.0.0.1:1/none_test", connect_args={"timeout": 2})
    monkeypatch.setattr(db, "get_engine", lambda: nowhere)
    r = client.get("/readyz")
    assert r.status_code == 503 and r.json() == {"status": "not ready", "problem": "database"}
    assert "secret" not in r.text and "nobody" not in r.text
