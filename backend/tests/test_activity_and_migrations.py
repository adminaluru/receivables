"""Activity log (admin's usage view) and Alembic migrations, including adopting a pre-Alembic database."""
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from alembic import command
from tests.conftest import make_user, upload


def test_activity_log_records_usage_without_secrets(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    client.post("/api/auth/login", json={"email": "u@x.com", "password": "my-secret-typo"})
    upload(client, h)

    assert client.get("/api/admin/activity", headers=h).status_code == 403
    r = client.get("/api/admin/activity", headers=admin_headers, params={"days": 7})
    assert r.status_code == 200
    summary = r.json()
    assert "my-secret-typo" not in r.text and "real-pass-12" not in r.text
    for event in ("login_success", "login_failed", "receipt_uploaded"):
        assert summary["events_by_type"].get(event, 0) >= 1, event
    assert "user_created" not in summary["events_by_type"]  # account actions live in the audit trail
    assert summary["days"] == 7 and len(summary["by_day"]) == 7
    assert summary["by_day"][-1]["active_users"] >= 2  # admin + user today
    assert summary["active_users"] >= 2
    newest = summary["recent"][0]
    assert newest["event"] == "receipt_uploaded" and newest["user_email"] == "u@x.com"
    assert client.get("/api/admin/activity", headers=admin_headers, params={"days": 999}).json()["days"] == 90


def _alembic_cfg(conn):
    from app.migrations import _config
    return _config(conn)


def test_pre_alembic_database_is_adopted_and_upgraded(tmp_path: Path, monkeypatch) -> None:
    from app import config, db
    from app.migrations import migrate

    url = f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("POSTGRES_DB", "")
    config.get_settings.cache_clear()
    engine = create_engine(url)
    try:
        # An old database: baseline tables, no alembic_version, and missing a column added later.
        with engine.begin() as conn:
            command.upgrade(_alembic_cfg(conn), "0001")
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE alembic_version"))
            conn.execute(text("ALTER TABLE receipts DROP COLUMN submitted_at"))
            conn.execute(text(
                "INSERT INTO users (id, email, full_name, password_hash, role, is_active, must_change_password, "
                "hourly_rate_cents, overtime_rate_cents, created_at) "
                "VALUES (5, 'old@x.com', 'Old', 'x', 'user', 1, 0, 2000, 3000, '2026-01-01')"))
            conn.execute(text(  # only an overtime rate was ever entered
                "INSERT INTO users (id, email, full_name, password_hash, role, is_active, must_change_password, "
                "hourly_rate_cents, overtime_rate_cents, created_at) "
                "VALUES (6, 'ot@x.com', 'Ot', 'x', 'user', 1, 0, NULL, 4500, '2026-01-01')"))

        migrate(engine)

        insp = inspect(engine)
        assert "activity_events" in insp.get_table_names()
        assert "submitted_at" in {c["name"] for c in insp.get_columns("receipts")}
        with engine.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0035"
            # the one-entry-per-slot expression index survives SQLite's table rebuilds (0020, 0021)
            assert conn.execute(text("SELECT count(*) FROM sqlite_master WHERE type = 'index' "
                                     "AND name = 'uq_time_entry_slot'")).scalar() == 1
            row = conn.execute(text(
                "SELECT hourly_rate_cents, overtime_rate_cents, requested_hourly_rate_cents, "
                "requested_overtime_rate_cents, rate_admin_comment FROM users WHERE id = 5")).one()
        # self-entered rates now wait for the admin's approval
        assert tuple(row) == (None, None, 2000, 3000, "")
        with engine.connect() as conn:
            row = conn.execute(text("SELECT overtime_rate_cents, requested_overtime_rate_cents FROM users WHERE id = 6")).one()
        assert tuple(row) == (None, 4500)

        migrate(engine)  # running again is a no-op
        with engine.begin() as conn:  # and it can be rolled back to the baseline
            command.downgrade(_alembic_cfg(conn), "0001")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT hourly_rate_cents FROM users WHERE id = 5")).scalar() == 2000
    finally:
        engine.dispose()
        db.reset_engine()
        config.get_settings.cache_clear()


def test_activity_log_failure_never_breaks_the_action(client: TestClient, admin_headers: dict, monkeypatch) -> None:
    from sqlalchemy.exc import OperationalError

    from app.repositories.activity import ActivityRepository

    def broken(self, event):
        raise OperationalError("INSERT", {}, Exception("disk full"))

    monkeypatch.setattr(ActivityRepository, "add", broken)
    r = client.post("/api/admin/users", headers=admin_headers, json={"email": "n@x.com", "first_name": "N", "last_name": "X", "employee_code": "E-N"})
    assert r.status_code == 201 and r.json()["user"]["email"] == "n@x.com"
    temp = r.json()["temporary_password"]
    assert client.post("/api/auth/login", json={"email": "n@x.com", "password": temp}).status_code == 200
