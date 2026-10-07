"""Each test gets a clean database, upload folder and checkpoint store, with the mock LLM.

Set TEST_DATABASE_URL to run against PostgreSQL (tables are dropped/recreated per test —
use a dedicated test database!). Without it, a throwaway SQLite file is used.
"""
import io
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-pass-123"

# Smallest valid JPEG header bytes — enough for the type sniffer; the mock AI never decodes it.
FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    test_db = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", test_db)  # overrides any POSTGRES_* in .env — tests DROP tables
    monkeypatch.setenv("POSTGRES_DB", "")
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "ckpt.db"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("ADMIN_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("RECEIPT_QUEUE_MODE", "inline")  # read receipts during the request, deterministically

    from app import config, db
    from app.agents import receipt_graph
    from app.llm import receipt_ai

    config.get_settings.cache_clear()
    db.reset_engine()
    receipt_graph.close_graph()
    receipt_ai.set_receipt_ai(None)

    from app import models  # noqa: F401  (registers tables on Base)
    db.Base.metadata.drop_all(db.get_engine())
    with db.get_engine().begin() as conn:  # so Alembic rebuilds from scratch each test
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")

    from app.main import app
    with TestClient(app) as c:
        yield c

    receipt_graph.close_graph()
    db.reset_engine()
    receipt_ai.set_receipt_ai(None)
    config.get_settings.cache_clear()


def login(client: TestClient, email: str, password: str) -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def admin_headers(client: TestClient) -> dict[str, str]:
    return login(client, ADMIN_EMAIL, ADMIN_PASSWORD)


def make_user(client: TestClient, admin_headers: dict[str, str], email: str) -> tuple[int, dict[str, str]]:
    """Admin creates a user; the user changes the temp password; returns (user_id, auth headers)."""
    r = client.post("/api/admin/users", headers=admin_headers,
                    json={"email": email, "full_name": email.split("@")[0], "temporary_password": "temp-pass-1"})
    assert r.status_code == 201, r.text
    uid = r.json()["id"]
    h = login(client, email, "temp-pass-1")
    r = client.post("/api/auth/change-password", headers=h,
                    json={"current_password": "temp-pass-1", "new_password": "real-pass-12"})
    assert r.status_code == 200, r.text
    return uid, login(client, email, "real-pass-12")


def upload(client: TestClient, headers: dict[str, str], content: bytes = FAKE_JPEG) -> dict:
    r = client.post("/api/receipts", headers=headers, files={"file": ("r.jpg", io.BytesIO(content), "image/jpeg")})
    assert r.status_code == 202, r.text
    return r.json()


def approve_rates(client: TestClient, admin_headers: dict[str, str], uid: int, headers: dict[str, str],
                  hourly: int = 2000, overtime: int = 3000) -> None:
    """User requests pay rates (cents/hour) and the admin approves them."""
    r = client.put("/api/timesheets/rates", headers=headers,
                   json={"hourly_rate_cents": hourly, "overtime_rate_cents": overtime})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/admin/users/{uid}/rates/approve", headers=admin_headers,
                    json={"hourly_rate_cents": hourly, "overtime_rate_cents": overtime})
    assert r.status_code == 200, r.text


def make_worker(client: TestClient, admin_headers: dict[str, str], email: str,
                hourly: int = 2000, overtime: int = 3000) -> tuple[int, dict[str, str]]:
    """A user whose pay rates are approved, so they can submit timesheets."""
    uid, h = make_user(client, admin_headers, email)
    approve_rates(client, admin_headers, uid, h, hourly, overtime)
    return uid, h
