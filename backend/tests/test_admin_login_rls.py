"""Admin-login connections open with app.system = on (db.py), so row-level security lets them see
every company even when the admin login is not a superuser but owns the tables (Azure Flexible
Server). The app's own engine never gets it. PostgreSQL only."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from tests.conftest import TEST_DATABASE_URL, per_worker

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL.startswith("postgresql"), reason="PostgreSQL only")

# Server-wide names, one set per parallel worker (per_worker: hw_owner_test -> hw_owner_gw0_test).
OWNER_ROLE, OWNER_PASSWORD, OWNER_DB = per_worker("hw_owner_test"), "Owner-Test-Pass-7", per_worker("hourwise_owner_test")
SYSTEM = "SELECT current_setting('app.system', true)"


def _separate_logins() -> bool:
    from app.config import get_settings
    s = get_settings()
    return s.app_sqlalchemy_url() != s.sqlalchemy_url()


# ------------------------------------------------------------- which connections carry app.system
def test_app_engine_connections_never_carry_app_system(client: TestClient) -> None:
    from app.db import get_engine
    with get_engine().connect() as conn:
        assert conn.exec_driver_sql(SYSTEM).scalar() in (None, "")


def test_admin_engine_connections_carry_app_system(client: TestClient) -> None:
    from app.db import admin_engine
    if not _separate_logins():
        pytest.skip("backend/.env has no separate APP_DB_USER: admin_engine() is the app's engine")
    with admin_engine() as engine, engine.connect() as conn:
        assert conn.exec_driver_sql(SYSTEM).scalar() == "on"


def test_app_system_survives_a_rollback_and_a_return_to_the_pool(client: TestClient) -> None:
    from app.db import admin_engine
    if not _separate_logins():
        pytest.skip("backend/.env has no separate APP_DB_USER: admin_engine() is the app's engine")
    with admin_engine() as engine:
        with engine.connect() as conn:
            pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar()
            conn.exec_driver_sql("SET app.system = 'off'")  # inside the open transaction
            conn.rollback()
            conn.exec_driver_sql("RESET app.system")  # back to the connection's own default
            assert conn.exec_driver_sql(SYSTEM).scalar() == "on"
        with engine.connect() as conn:  # the same connection, checked out again from the pool
            assert conn.exec_driver_sql("SELECT pg_backend_pid()").scalar() == pid
            assert conn.exec_driver_sql(SYSTEM).scalar() == "on"


def test_orm_sessions_on_the_admin_engine_keep_their_company_scope(client: TestClient) -> None:
    from sqlalchemy.orm import Session

    from app.db import admin_engine
    from app.tenancy import mark_request, scope_to_company
    with admin_engine() as engine, Session(engine) as db:
        mark_request(db)
        scope_to_company(db, 1)
        assert db.execute(text(SYSTEM)).scalar() == "off"  # tenancy.py sets it per transaction
        assert db.execute(text("SELECT current_setting('app.company_id', true)")).scalar() == "1"


# ------------------------------------------------------------- a non-superuser admin that owns the tables
def _server():
    """The test server on the existing (superuser) test login, in autocommit for CREATE/DROP."""
    return create_engine(make_url(TEST_DATABASE_URL), isolation_level="AUTOCOMMIT")


def _drop_owner_database(server) -> None:  # noqa: ANN001
    with server.connect() as conn:
        conn.exec_driver_sql(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{OWNER_DB}'")
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {OWNER_DB}")
        conn.exec_driver_sql(f"DROP ROLE IF EXISTS {OWNER_ROLE}")


@pytest.fixture()
def owner_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A fresh database owned by a NOSUPERUSER NOBYPASSRLS login, like Azure's admin. This process
    then runs as that login only, the way scripts do (use_admin_login)."""
    from app import config, db
    server = _server()
    with server.connect() as conn:
        allowed = conn.exec_driver_sql("SELECT rolsuper OR rolcreaterole FROM pg_roles WHERE rolname = current_user").scalar()
    if not allowed:
        pytest.skip("the test login can't create roles")
    _drop_owner_database(server)
    with server.connect() as conn:
        conn.exec_driver_sql(f"CREATE ROLE {OWNER_ROLE} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE "
                             f"PASSWORD '{OWNER_PASSWORD}'")
        conn.exec_driver_sql(f"CREATE DATABASE {OWNER_DB} OWNER {OWNER_ROLE}")
    owner_url = make_url(TEST_DATABASE_URL).set(username=OWNER_ROLE, password=OWNER_PASSWORD, database=OWNER_DB)
    for name, value in {"DATABASE_URL": owner_url.render_as_string(hide_password=False), "POSTGRES_DB": "",
                        "APP_DB_USER": "", "APP_DB_PASSWORD": "", "APP_ENV": "development", "JWT_SECRET": "x" * 40,
                        "UPLOAD_DIR": str(tmp_path / "uploads"), "CHECKPOINT_DB_PATH": str(tmp_path / "ckpt.db"),
                        "LLM_PROVIDER": "mock", "EMAIL_WORKER_ENABLED": "false", "SMTP_HOST": "",
                        "APP_BASE_URL": ""}.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    monkeypatch.setattr(db, "_admin_login", False)  # put back afterwards, whatever happens
    db.use_admin_login()
    yield owner_url
    db.reset_engine()
    config.get_settings.cache_clear()
    _drop_owner_database(server)
    server.dispose()


def test_a_non_superuser_owner_migrates_seeds_and_resets(owner_database) -> None:  # noqa: ANN001
    from app import db
    from app.migrations import migrate
    from app.models import Company, User
    from scripts import seed

    with db.admin_engine() as engine:
        migrate(engine)
    assert seed.seed() == 0
    with db.session_factory()() as session:
        seeded = [c.id for c in session.scalars(select(Company).where(Company.slug.in_(seed.SEED_SLUGS)))]
        users_before = len(session.scalars(select(User).where(User.company_id.in_(seeded))).all())
    assert len(seeded) == 2 and users_before > 0

    # The control: the same owner WITHOUT app.system is filtered by its own forced RLS and sees no rows,
    # which is exactly why the seed reset's DELETEs would otherwise remove nothing.
    plain = create_engine(owner_database)
    with plain.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM users").scalar() == 0
    plain.dispose()

    assert sorted(seed.delete_seed_companies()) == sorted(seeded)
    with db.admin_engine() as engine, engine.connect() as conn:
        for table in seed._COMPANY_TABLES:
            left = conn.execute(text(f"SELECT count(*) FROM {table} WHERE company_id = ANY(:ids)"), {"ids": seeded})
            assert left.scalar() == 0, table
        assert conn.execute(text("SELECT count(*) FROM companies WHERE id = ANY(:ids)"), {"ids": seeded}).scalar() == 0
        assert conn.exec_driver_sql("SELECT count(*) FROM companies").scalar() > 0  # Kalven is still there
