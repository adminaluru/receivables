"""Each test gets a clean database, upload folder and checkpoint store, with the mock LLM.

To run against PostgreSQL, set TEST_POSTGRES_DB (in the environment or backend/.env): the tests use
the app's POSTGRES_* server and login with that database instead. TEST_DATABASE_URL (a full URL)
overrides it. Tables are dropped/recreated per test, so the database name must end in "_test" —
anything else is refused. With neither set, a throwaway SQLite file is used. On PostgreSQL the app
under test connects as APP_DB_USER (if set), so that login needs access to the test database too.
"""
import io
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url

from app.config import ENV_FILE, Settings

# Live progress (backend/.test-progress.json) and per-test run times (backend/.test-durations.json).
pytest_plugins = ["tests.progress_plugin"]


def _test_database_url() -> str:
    """TEST_DATABASE_URL, else the app's PostgreSQL settings with the database set to TEST_POSTGRES_DB,
    else "" (SQLite). The environment wins over backend/.env, like the app's own settings."""
    file_values = dotenv_values(ENV_FILE)
    url = os.environ.get("TEST_DATABASE_URL") or file_values.get("TEST_DATABASE_URL")
    if url:
        return url
    name = os.environ.get("TEST_POSTGRES_DB") or file_values.get("TEST_POSTGRES_DB")
    if not name:
        return ""
    return Settings().sqlalchemy_url().set(database=name).render_as_string(hide_password=False)


TEST_DATABASE_URL = _test_database_url()


def pytest_configure(config: pytest.Config) -> None:
    """Refuse to start against any database not named *_test — the tests drop its tables."""
    if TEST_DATABASE_URL and not (make_url(TEST_DATABASE_URL).database or "").endswith("_test"):
        raise pytest.UsageError("The test database's name must end in '_test' (the tests drop its tables)")


ADMIN_EMAIL = "admin@example.com"
ADMIN_PASSWORD = "admin-pass-123"

# Smallest valid JPEG header bytes — enough for the type sniffer; the mock AI never decodes it.
FAKE_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
TEST_BANK_KEY = "dGVzdC1vbmx5LWludm9pY2UtYmFuay1rZXktMzJieXQ="  # a valid Fernet key, for tests only


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    test_db = TEST_DATABASE_URL or f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", test_db)  # overrides any POSTGRES_* in .env — tests DROP tables
    monkeypatch.setenv("POSTGRES_DB", "")
    monkeypatch.setenv("CHECKPOINT_DB_PATH", str(tmp_path / "ckpt.db"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("ADMIN_EMAIL", ADMIN_EMAIL)
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN_PASSWORD)
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("APP_ENV", "development")  # the ADMIN_EMAIL owner bootstrap runs in development only
    monkeypatch.setenv("RECEIPT_QUEUE_MODE", "inline")  # read receipts during the request, deterministically
    # Never send real email from tests, whatever backend/.env says; tests that need it turn it on.
    for name in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM", "INQUIRY_NOTIFY_TO", "APP_BASE_URL",
                 "PLATFORM_CONTACT_EMAIL"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("INVOICE_BANK_KEY", TEST_BANK_KEY)  # never the key in backend/.env
    monkeypatch.setenv("EMAIL_WORKER_ENABLED", "false")  # no background mail thread; tests call the services
    monkeypatch.setenv("AGENT_RUNNER_ENABLED", "false")  # no agent runner thread; tests call it directly

    from app import config, db
    from app.agents import receipt_graph
    from app.llm import receipt_ai

    config.get_settings.cache_clear()
    db.reset_engine()
    receipt_graph.close_graph()
    receipt_ai.set_receipt_ai(None)

    from app import models  # noqa: F401  (registers tables on Base)
    # Dropping tables needs the admin login; the app under test then connects as APP_DB_USER (when
    # backend/.env sets it), so on PostgreSQL the suite proves the app needs nothing beyond row access.
    with db.admin_engine() as engine:
        db.Base.metadata.drop_all(engine)
        with engine.begin() as conn:  # so Alembic rebuilds from scratch each test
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
    """The seeded ADMIN_EMAIL account — the SUPER ADMIN (it can do everything an admin can)."""
    return login(client, ADMIN_EMAIL, ADMIN_PASSWORD)


@contextmanager
def capture_mail() -> Iterator[list[dict]]:
    """Email switched on for the duration; outgoing mail captured instead of sent. Whatever was set
    before (a test's own outbox fixture, or no email at all) is back afterwards."""
    from app import config, mailer
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("SMTP_HOST", "smtp.example.com")
            mp.setenv("SMTP_FROM", "hourwise@example.com")
            config.get_settings.cache_clear()
            sent: list[dict] = []
            mp.setattr(mailer, "send", lambda to, subject, body, reply_to=None, from_name=None, cc=None, bcc=None,
                       attachments=None: sent.append({"to": to, "subject": subject, "body": body, "from_name": from_name,
                                                      "cc": cc or [], "bcc": bcc or [],
                                                      "attachments": attachments or []}))
            yield sent
    finally:
        config.get_settings.cache_clear()


def emailed_password(sent: list[dict], to: str) -> str:
    """The temporary password in the email sent to `to` (admins get theirs by email only)."""
    bodies = [m["body"] for m in sent if m["to"] == [to] and "Temporary password: " in m["body"]]
    assert len(bodies) == 1, sent
    return bodies[0].split("Temporary password: ", 1)[1].split()[0]


def _create_account(client: TestClient, creator_headers: dict[str, str], email: str, kind: str,
                    password: str) -> tuple[int, dict[str, str]]:
    """Create an account (kind = "users" | "admins"), sign in with the one-time temporary password,
    set `password`; returns (id, auth headers)."""
    with capture_mail() as sent:
        r = client.post(f"/api/admin/{kind}", headers=creator_headers,
                        json={"email": email, "first_name": email.split("@")[0], "last_name": "Test",
                              "employee_code": f"E-{email}" if kind == "users" else ""})
    assert r.status_code == 201, r.text
    body = r.json()
    uid = body["user"]["id"]
    temp = emailed_password(sent, email) if kind == "admins" else body["temporary_password"]
    h = login(client, email, temp)
    r = client.post("/api/auth/change-password", headers=h, json={"current_password": temp, "new_password": password})
    assert r.status_code == 200, r.text
    return uid, login(client, email, password)


def make_user(client: TestClient, admin_headers: dict[str, str], email: str) -> tuple[int, dict[str, str]]:
    """Admin creates a user; the user replaces the temporary password with "real-pass-12"."""
    return _create_account(client, admin_headers, email, "users", "real-pass-12")


def make_admin(client: TestClient, creator_headers: dict[str, str], email: str) -> tuple[int, dict[str, str]]:
    """A regular admin (password "admin-pass-12")."""
    return _create_account(client, creator_headers, email, "admins", "admin-pass-12")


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
