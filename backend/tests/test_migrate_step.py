"""MIGRATE_ON_STARTUP off: the app never migrates; it refuses to start until the database is at the
code's latest migration, and /readyz says "migrations" whenever it falls behind."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text


def _set_version(version: str) -> None:
    from app.db import admin_engine
    with admin_engine() as engine, engine.begin() as conn:
        conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": version})


def test_a_database_behind_the_code_stops_startup_until_migrated(client: TestClient,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    from alembic.script import ScriptDirectory

    from app import config
    from app.main import app
    from app.migrations import _config, head_revision
    previous = ScriptDirectory.from_config(_config(None)).get_revision(head_revision()).down_revision
    monkeypatch.setenv("MIGRATE_ON_STARTUP", "false")
    config.get_settings.cache_clear()
    try:
        _set_version(previous)  # as if the code was updated but the migrate step hasn't run yet
        assert client.get("/readyz").json() == {"status": "not ready", "problem": "migrations"}
        with pytest.raises(RuntimeError, match=f"database is at migration {previous}"), TestClient(app):
            pass  # startup refuses, and it didn't migrate on its own
        _set_version(head_revision())  # the migrate step ran
        with TestClient(app) as started:
            assert started.get("/readyz").json() == {"status": "ready"}
    finally:
        _set_version(head_revision())
        config.get_settings.cache_clear()
