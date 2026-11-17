"""Each test gets a clean database, upload folder and checkpoint store, with the mock LLM.

backend/.env is never read in a test run (HOURWISELY_TEST_RUN=1, see app/config.py): the tests take
their settings from the environment only, exactly as in CI. On the laptop, put them in
backend/.env.test (never committed); it is loaded into the environment here, and a value already in
the environment wins. To run against PostgreSQL, set TEST_DATABASE_URL (a full URL), or
TEST_POSTGRES_DB plus POSTGRES_HOST/PORT/USER/PASSWORD. The database name must end in "_test" —
anything else is refused. With neither set, a throwaway SQLite file is used. On PostgreSQL the app
under test connects as APP_DB_USER (if set).

Two guards keep every test off any real database, whatever a test forgets to set up: the app opens
no database not named *_test in a test run (app/db.py, also in any app process a test starts), and
in this process every SQLAlchemy connection is checked again as it opens (_only_test_databases).
A test that skips the client fixture has no database at all (backend/.env is off), so it fails
loudly instead of quietly using another one.

Before each test every table is dropped and all migrations run from empty. (Copying a migrated
template database instead was measured in P6-19 and saved nothing on the laptop.)

Passwords are hashed at a cheap strength in tests (app.security.use_test_rounds): at the production
strength about half of the suite's time went to hashing and checking passwords (P6-19).

Never two runs at once (they would share the server's test databases): on PostgreSQL a run takes an
advisory lock at the start, and a second run fails at once with a clear message.

In parallel (pytest -n N, pytest-xdist): each worker runs on its own database, <db>_gw<N>_test, made
when the worker starts and dropped when it ends (tests/worker_databases.py); everything else is per
worker already (tmp_path for uploads and checkpoints, the in-memory mail outbox). The lock is taken
once, by the main process, for the whole run. A run where not every worker started fails at the end.
Database pools are small in tests (TEST_DB_POOL_SIZE), so every worker fits under max_connections.
"""
import io
import logging
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event
from sqlalchemy.engine import make_url

from app.config import BACKEND_DIR, TEST_RUN_FLAG, Settings

# Before any settings are read: this is a test run (no backend/.env, *_test databases only), and the
# flag reaches every process a test starts. Then the laptop's test settings, if any (CI has none).
os.environ[TEST_RUN_FLAG] = "1"
TEST_ENV_FILE = BACKEND_DIR / ".env.test"
load_dotenv(TEST_ENV_FILE, override=False)

from tests.worker_databases import WorkerDatabase, bootstrap_app_login, remove_leftovers, worker_name  # noqa: E402

# Live progress (backend/.test-progress.json) and per-test run times (backend/.test-durations.json).
pytest_plugins = ["tests.progress_plugin"]


def _test_database_url() -> str:
    """TEST_DATABASE_URL, else the POSTGRES_* settings with the database set to TEST_POSTGRES_DB, else
    "" (SQLite). From the environment only (backend/.env.test is already in it)."""
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        return url
    name = os.environ.get("TEST_POSTGRES_DB")
    if not name:
        return ""
    return Settings(postgres_db=name).sqlalchemy_url().render_as_string(hide_password=False)


@event.listens_for(Engine, "do_connect")
def _only_test_databases(dialect, _record, _cargs, cparams) -> None:  # noqa: ANN001
    """Every SQLAlchemy connection this process opens, from any engine (the app's, a test's own, the
    harness's): refused unless its database is a *_test one. The driver's own parsed database name."""
    if dialect.name == "sqlite":
        return
    name = str(cparams.get("database") or "")
    if not name.endswith("_test"):
        from app.db import NotATestDatabase
        raise NotATestDatabase(f"Test run: refusing to connect to the database {name!r} (not a *_test database)")


WORKER = os.environ.get("PYTEST_XDIST_WORKER", "")  # "gw0", "gw1", ... in a pytest-xdist worker; "" otherwise


def per_worker(name: str) -> str:
    """A server-wide name (a database or a role, ending in _test) made unique to this xdist worker:
    hourwise_owner_test -> hourwise_owner_gw0_test. Unchanged when not running in parallel."""
    return worker_name(name, WORKER)


BASE_DATABASE_URL = _test_database_url()  # the database the settings name; the run's lock lives there
TEST_DATABASE_URL = BASE_DATABASE_URL     # the one this process's tests use: in a worker, its own
if WORKER and BASE_DATABASE_URL.startswith("postgresql"):
    TEST_DATABASE_URL = make_url(BASE_DATABASE_URL).set(
        database=per_worker(make_url(BASE_DATABASE_URL).database or "")).render_as_string(hide_password=False)
    os.environ["TEST_DATABASE_URL"] = TEST_DATABASE_URL  # the agent harness (evals/) names its copies from it


RUN_LOCK_KEY = 4_857_193_201  # pg_try_advisory_lock key: one test run per database server
_run_lock: dict = {}
# Per engine at most 4 connections (production: 5 + 10). Measured peak with -n 8: 29 connections in all,
# never more than 2 per database; worst case at -n 8: 8 workers x 2 engines x 4 + ~10 = ~74 of 97.
TEST_DB_POOL_SIZE, TEST_DB_MAX_OVERFLOW = 2, 2
_worker_database: dict = {}
_workers_ready: set[str] = set()
TEST_HASH_ROUNDS = 4             # bcrypt's lowest strength; production is 12 or more (PASSWORD_HASH_ROUNDS)
AGENT_THREAD_WAIT = 10.0         # seconds to wait for agent-job-* threads after a test
log = logging.getLogger("tests")


def pytest_configure(config: pytest.Config) -> None:
    """Refuse to start against any database not named *_test — the tests drop its tables. On
    PostgreSQL, the main process takes the run's advisory lock (once per run, however many workers)
    and an xdist worker makes its own database."""
    if BASE_DATABASE_URL and not (make_url(BASE_DATABASE_URL).database or "").endswith("_test"):
        raise pytest.UsageError("The test database's name must end in '_test' (the tests drop its tables)")
    from app import security
    security.use_test_rounds(TEST_HASH_ROUNDS)
    os.environ["DB_POOL_SIZE"], os.environ["DB_MAX_OVERFLOW"] = str(TEST_DB_POOL_SIZE), str(TEST_DB_MAX_OVERFLOW)
    if not BASE_DATABASE_URL.startswith("postgresql"):
        return
    if hasattr(config, "workerinput"):  # an xdist worker: the main process holds the lock
        database = WorkerDatabase(BASE_DATABASE_URL, WORKER)
        database.create()
        _worker_database["db"] = database
        return
    from sqlalchemy import create_engine, text
    from sqlalchemy.pool import NullPool

    from app import db
    url = make_url(BASE_DATABASE_URL)
    engine = create_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT", connect_args=db.connect_args(url))
    conn = engine.connect()
    if not conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": RUN_LOCK_KEY}).scalar():
        conn.close()
        engine.dispose()
        raise pytest.UsageError(
            "Another test run is already using this database server's test databases. Never two runs at "
            "once: wait for it to finish (or stop it), then start again.")
    _run_lock.update(conn=conn, engine=engine)
    # Holding the lock, nothing else uses the worker databases: clear what a crashed run left behind.
    _run_lock["leftovers"] = remove_leftovers(BASE_DATABASE_URL)
    # The app's login exists before any worker starts (workers then only give it rights on their own
    # database, so they never race to create it). Already there: nothing changes.
    bootstrap_app_login(BASE_DATABASE_URL)


def pytest_unconfigure(config: pytest.Config) -> None:
    from app import security
    security.use_test_rounds(None)
    database = _worker_database.pop("db", None)
    if database is not None:
        database.close()
    conn, engine = _run_lock.pop("conn", None), _run_lock.pop("engine", None)
    if conn is not None:
        conn.close()
        engine.dispose()


@pytest.hookimpl(optionalhook=True)
def pytest_testnodeready(node) -> None:  # noqa: ANN001  (xdist, main process: a worker is up)
    _workers_ready.add(node.gateway.id)


def _workers_wanted(config: pytest.Config) -> int:
    if hasattr(config, "workerinput") or not config.pluginmanager.hasplugin("xdist"):
        return 0
    return int(config.getoption("numprocesses", None) or 0)


def _lock_still_held() -> bool | None:
    """Re-check, on the lock's own connection, that this run still holds the lock (None: no lock here)."""
    conn = _run_lock.get("conn")
    if conn is None:
        return None
    from sqlalchemy import text
    try:
        return bool(conn.execute(text(
            "SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid() AND granted "
            "AND ((classid::bigint << 32) | objid::bigint) = :k AND objsubid = 1"), {"k": RUN_LOCK_KEY}).scalar())
    except Exception:  # noqa: BLE001  (the connection died: the lock went with it)
        return False


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """The run fails if it lost its lock along the way (another run could have started), or, in
    parallel, unless every worker asked for (-n N) started."""
    wanted = _workers_wanted(session.config)
    _run_lock["held_at_end"] = _lock_still_held()
    if (wanted and len(_workers_ready) < wanted) or _run_lock["held_at_end"] is False:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter, exitstatus: int, config: pytest.Config) -> None:  # noqa: ANN001
    if _run_lock.get("leftovers"):
        terminalreporter.write_line("Removed at the start (left by an earlier run): " + ", ".join(_run_lock["leftovers"]))
    held = _run_lock.get("held_at_end")
    if held is not None:
        terminalreporter.write_line("run lock: held to the end - OK" if held else
                                    "run lock: LOST during the run (its connection closed) - FAILED")
    wanted = _workers_wanted(config)
    if wanted:
        started = ", ".join(sorted(_workers_ready, key=lambda w: int(w.removeprefix("gw"))))
        verdict = "OK" if len(_workers_ready) >= wanted else "FAILED: not every worker started"
        terminalreporter.write_line(f"xdist workers: {len(_workers_ready)} of {wanted} started ({started}) - {verdict}")


def wait_for_agent_threads(timeout: float = AGENT_THREAD_WAIT) -> list[str]:
    """Agent jobs run in agent-job-* threads; the next test starts only once they are done. Returns
    the names of any still running after `timeout`."""
    deadline = time.monotonic() + timeout
    for t in [t for t in threading.enumerate() if t.name.startswith("agent-job-")]:
        t.join(max(0.0, deadline - time.monotonic()))
    return [t.name for t in threading.enumerate() if t.name.startswith("agent-job-") and t.is_alive()]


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
    still_running = wait_for_agent_threads()  # so no job of this test touches the next one's tables
    if still_running:
        log.warning("Agent threads still running after the test: %s", ", ".join(still_running))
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
