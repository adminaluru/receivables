"""The migrate step (scripts/migrate.py + scripts/db_bootstrap.py) on a fresh database owned by a
NOSUPERUSER NOBYPASSRLS admin with CREATEROLE, like Azure Flexible Server's: it creates the app's
restricted login, migrates, grants (leads stay insert-only) and checks row-level security."""
import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from tests.conftest import TEST_DATABASE_URL, per_worker
from tests.test_admin_login_rls import _server

pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL.startswith("postgresql"), reason="PostgreSQL only")

# Server-wide names, one set per parallel worker (per_worker: hw_boot_app_test -> hw_boot_app_gw0_test).
OWNER, OWNER_PASSWORD = per_worker("hw_boot_owner_test"), "Boot-Owner-Pass-7"
APP, APP_PASSWORD, NEW_APP_PASSWORD = per_worker("hw_boot_app_test"), "Boot-App-Pass-8", "Boot-App-New-9"
DB = per_worker("hourwise_boot_test")


def _drop_all(server) -> None:  # noqa: ANN001
    with server.connect() as conn:
        conn.exec_driver_sql(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{DB}'")
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {DB}")
        conn.exec_driver_sql(f"DROP ROLE IF EXISTS {APP}")
        conn.exec_driver_sql(f"DROP ROLE IF EXISTS {OWNER}")


@pytest.fixture()
def azure_like(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app import config, db
    server = _server()
    _drop_all(server)
    with server.connect() as conn:
        conn.exec_driver_sql(f"CREATE ROLE {OWNER} LOGIN NOSUPERUSER NOBYPASSRLS CREATEROLE PASSWORD '{OWNER_PASSWORD}'")
        conn.exec_driver_sql(f"CREATE DATABASE {DB} OWNER {OWNER}")
    owner_url = make_url(TEST_DATABASE_URL).set(username=OWNER, password=OWNER_PASSWORD, database=DB)
    for name, value in {"DATABASE_URL": owner_url.render_as_string(hide_password=False), "POSTGRES_DB": "",
                        "APP_DB_USER": APP, "APP_DB_PASSWORD": APP_PASSWORD, "APP_ENV": "production",
                        "MIGRATE_ON_STARTUP": "false", "UPLOAD_DIR": str(tmp_path / "uploads")}.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    monkeypatch.setattr(db, "_admin_login", False)
    yield owner_url
    db.reset_engine()
    config.get_settings.cache_clear()
    _drop_all(server)
    server.dispose()


def _as(url, user: str, password: str):  # noqa: ANN001, ANN202
    return create_engine(url.set(username=user, password=password))


def _can_sign_in(url, password: str) -> bool:  # noqa: ANN001
    engine = _as(url, APP, password)
    try:
        with engine.connect():
            return True
    except DBAPIError:
        return False
    finally:
        engine.dispose()


def _reset(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    from app import config, db
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()
    db.reset_engine()
    monkeypatch.setattr(db, "_admin_login", False)


def test_the_migrate_step_sets_up_a_restricted_login(azure_like, capsys: pytest.CaptureFixture) -> None:  # noqa: ANN001
    from scripts import migrate
    assert migrate.main([]) == 0
    out = capsys.readouterr().out
    assert f"App login {APP}: created." in out and "All checks passed." in out
    app = _as(azure_like, APP, APP_PASSWORD)
    with app.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM users").scalar() == 0  # allowed, but RLS shows nothing
        assert conn.exec_driver_sql("SELECT count(*) FROM alembic_version").scalar() == 1  # /readyz needs it
        with pytest.raises(DBAPIError, match="permission denied"):
            conn.exec_driver_sql("SELECT count(*) FROM leads")  # migration 0017: insert-only
    app.dispose()


def test_the_password_is_set_only_on_creation_unless_reset(azure_like, monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
                                                           capsys: pytest.CaptureFixture) -> None:
    from scripts import migrate
    assert migrate.main([]) == 0
    _reset(monkeypatch, APP_DB_PASSWORD=NEW_APP_PASSWORD)
    assert migrate.main([]) == 0  # a routine re-run with a different password in the settings
    assert f"App login {APP}: kept." in capsys.readouterr().out
    assert _can_sign_in(azure_like, APP_PASSWORD) and not _can_sign_in(azure_like, NEW_APP_PASSWORD)
    _reset(monkeypatch)
    assert migrate.main(["--reset-app-password"]) == 0
    assert f"App login {APP}: password reset." in capsys.readouterr().out
    assert _can_sign_in(azure_like, NEW_APP_PASSWORD) and not _can_sign_in(azure_like, APP_PASSWORD)


def test_the_checks_catch_weakened_security(azure_like, monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
                                            capsys: pytest.CaptureFixture) -> None:
    from scripts import db_bootstrap, migrate
    assert migrate.main([]) == 0
    owner = create_engine(azure_like)
    with owner.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE users NO FORCE ROW LEVEL SECURITY")
        conn.exec_driver_sql(f"GRANT SELECT ON leads TO {APP}")
    owner.dispose()
    _reset(monkeypatch)
    assert db_bootstrap.main(["--check"]) == 1
    out = capsys.readouterr().out
    assert "users does not have row-level security enabled and forced" in out
    assert "has SELECT on leads" in out
    _reset(monkeypatch)
    assert migrate.main([]) == 1  # re-granting puts leads back to insert-only; the forced RLS is still missing
    out = capsys.readouterr().out
    assert "users does not have row-level security" in out and "leads" not in out.split("PROBLEM")[-1]


def test_the_step_refuses_weak_or_shared_passwords(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    from app import config
    from scripts import migrate
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+pg8000://hw_admin:Shared-Pass-123@db/hourwisely")
    monkeypatch.setenv("APP_DB_USER", "hw_app")
    monkeypatch.setenv("APP_DB_PASSWORD", "Shared-Pass-123")
    config.get_settings.cache_clear()
    try:
        assert migrate.main([]) == 1
        out = capsys.readouterr().out
        assert "same as the admin login's password" in out and "Shared-Pass-123" not in out
    finally:
        config.get_settings.cache_clear()


def test_the_password_travels_as_a_scram_verifier() -> None:
    from scripts.db_bootstrap import _role, scram_sha256
    verifier = scram_sha256("p@ss'; DROP ROLE x; --")
    assert re.fullmatch(r"SCRAM-SHA-256\$4096:[A-Za-z0-9+/=]+\$[A-Za-z0-9+/=]+:[A-Za-z0-9+/=]+", verifier)
    assert "DROP" not in verifier
    for bad in ('x"; DROP ROLE y; --', "Upper", "1starts_with_digit", ""):
        with pytest.raises(ValueError):
            _role(bad)
