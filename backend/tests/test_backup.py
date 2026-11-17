"""scripts/backup.py: a dump and restore made entirely by a NOSUPERUSER NOBYPASSRLS owner (like Azure's
admin) keeps every row of every company. PostgreSQL only; skipped when pg_dump isn't installed."""
import shutil
from pathlib import Path

import pytest

from tests.conftest import per_worker
from tests.test_admin_login_rls import OWNER_ROLE, _server, owner_database  # noqa: F401  (fixture)

RESTORE_DB = per_worker("hourwise_restore_test")  # one per parallel worker
WINDOWS_PG = Path(r"C:\Program Files\PostgreSQL")


def _pg_bin_dir() -> str:
    if shutil.which("pg_dump"):
        return ""
    found = sorted(WINDOWS_PG.glob("*/bin/pg_dump.exe")) if WINDOWS_PG.is_dir() else []
    if not found:
        pytest.skip("pg_dump is not installed")
    return str(found[-1].parent)


def _drop_restore_db(server) -> None:  # noqa: ANN001
    with server.connect() as conn:
        conn.exec_driver_sql(f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{RESTORE_DB}'")
        conn.exec_driver_sql(f"DROP DATABASE IF EXISTS {RESTORE_DB}")


def test_the_owner_backs_up_and_restores_every_row(owner_database, tmp_path: Path,  # noqa: F811
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    from app import config, db
    from app.migrations import migrate
    from scripts import backup, seed

    monkeypatch.setenv("PG_BIN_DIR", _pg_bin_dir())
    config.get_settings.cache_clear()
    with db.admin_engine() as engine:
        migrate(engine)
    assert seed.seed() == 0
    server = _server()
    _drop_restore_db(server)
    with server.connect() as conn:  # an empty database the same owner owns, like a restore drill's scratch DB
        conn.exec_driver_sql(f"CREATE DATABASE {RESTORE_DB} OWNER {OWNER_ROLE}")
    try:
        backup.dump(tmp_path / "hw.dump")
        backup.restore(tmp_path / "hw.dump", RESTORE_DB)

        assert backup.compare(RESTORE_DB) == []
        restored = backup.counts(RESTORE_DB)
        # Real rows, not "0 = 0": every company's data came across.
        for table in ("companies", "users", "time_entries", "timesheet_submissions", "receipts", "invoices",
                      "payments", "audit_log", "policy_versions"):
            assert restored[table] > 0, table
        assert restored["companies"] >= 3  # Kalven and both seed companies
    finally:
        db.reset_engine()
        _drop_restore_db(server)
        server.dispose()


def test_a_restore_never_overwrites_the_configured_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from app import config
    from scripts import backup
    monkeypatch.setenv("DATABASE_URL", "postgresql+pg8000://admin:x@db/hourwisely")
    config.get_settings.cache_clear()
    try:
        with pytest.raises(SystemExit, match="Refusing to restore over the configured database"):
            backup.restore(tmp_path / "x.dump", "hourwisely")
    finally:
        config.get_settings.cache_clear()
