"""The guards that keep a test run off any real database (P6-19 follow-up).

The full suite once passed on the laptop only because one test, missing its fixture, quietly fell
back to backend/.env and its development database; in CI (no .env) it failed. Now a test run never
reads backend/.env, and no database whose name doesn't end in "_test" can be opened: not by the app
in this process, not by an app process a test starts, and not by any engine at all in this process.
No database needed: every refusal happens before a connection is tried (the addresses below point
at port 1, where nothing listens, so a refusal that came too late would show a connection error).
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url

from app import config, db
from app.config import TEST_RUN_FLAG, Settings

BACKEND = Path(__file__).resolve().parents[1]
NOWHERE = "postgresql+pg8000://nobody:secret@127.0.0.1:1"


def test_the_test_run_flag_is_set() -> None:
    assert os.environ.get(TEST_RUN_FLAG) == "1" and config.is_test_run()


def test_a_test_run_never_reads_backend_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("POSTGRES_DB=from_the_env_file\nMAX_UPLOAD_MB=77\n")
    monkeypatch.setitem(Settings.model_config, "env_file", dotenv)
    monkeypatch.delenv("POSTGRES_DB", raising=False)
    monkeypatch.delenv("MAX_UPLOAD_MB", raising=False)
    s = Settings(app_env="development")
    assert s.postgres_db != "from_the_env_file" and s.max_upload_mb != 77
    monkeypatch.delenv(TEST_RUN_FLAG)                       # outside a test run the same file is read
    assert Settings(app_env="development").postgres_db == "from_the_env_file"


@pytest.mark.parametrize("url", [
    f"{NOWHERE}/hourwisely_dev",
    f"{NOWHERE}/hourwisely_dev?application_name=x_test",   # ends in "_test" as text, not by name
    f"{NOWHERE}/hourwisely_dev?sslmode=require",
    f"{NOWHERE}/_test_hourwisely",
    f"{NOWHERE}/",                                          # no database name at all
])
def test_the_app_refuses_a_database_not_named_test(url: str) -> None:
    with pytest.raises(db.NotATestDatabase, match="refusing to open"):
        db.refuse_unless_test_database(url)
    with pytest.raises(db.NotATestDatabase):
        db.admin_engine_for(make_url(url))                  # the app's own engine maker checks too


@pytest.mark.parametrize("url", [
    f"{NOWHERE}/hourwise_test",
    f"{NOWHERE}/hourwise_test?sslmode=require",              # a query string doesn't trip it
    f"{NOWHERE}/hourwise_gw3_test?application_name=hourwisely_dev",
    "sqlite:///C:/tmp/throwaway.db",                        # SQLite: a throwaway file
])
def test_the_app_allows_a_test_database(url: str) -> None:
    db.refuse_unless_test_database(url)


def test_outside_a_test_run_the_app_check_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(TEST_RUN_FLAG)
    db.refuse_unless_test_database(f"{NOWHERE}/hourwisely_dev")


def test_any_engine_in_this_process_refuses_a_database_not_named_test() -> None:
    """The second guard (tests/conftest.py): on every connection, whoever made the engine."""
    engine = create_engine(f"{NOWHERE}/hourwisely_dev_guard?application_name=x_test")
    try:
        with pytest.raises(db.NotATestDatabase, match="refusing to connect"):
            engine.connect()
    finally:
        engine.dispose()


def test_an_app_process_refuses_a_database_not_named_test() -> None:
    """An app process a test starts inherits the flag (and never reads backend/.env)."""
    env = {**os.environ, TEST_RUN_FLAG: "1", "APP_ENV": "development",
           "DATABASE_URL": f"{NOWHERE}/hourwisely_dev_guard?sslmode=x_test"}
    code = "from app import db; db.get_engine(); print('OPENED')"
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env,
                         capture_output=True, text=True, timeout=120)
    assert out.returncode != 0 and "OPENED" not in out.stdout
    assert "NotATestDatabase" in out.stderr and "hourwisely_dev_guard" in out.stderr
