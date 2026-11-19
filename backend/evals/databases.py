"""A fresh database for every scenario (P6-11, owner 2026-11-12).

A transaction can't hold a scenario: proposals, the accept path and the daily send all commit, and the
mail worker opens its own sessions. So the demo seed is built once into a template database, and every
scenario runs on its own copy (PostgreSQL: CREATE DATABASE ... TEMPLATE; SQLite: a copied file), which
is dropped afterwards.

The server is the test server (TEST_DATABASE_URL, else TEST_POSTGRES_DB, as tests/conftest.py), else a
SQLite file in a temporary folder. Every database the harness makes is named *_test, beside the test
database, and nothing else on the server is ever touched.

While the harness runs, the app's settings point at the scenario's database through DATABASE_URL, so
the app itself connects as it always does: the app's restricted login when APP_DB_USER is set.
"""
import os
import secrets
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL, Engine, create_engine, make_url, text

from app import config, db
from app.config import ENV_FILE, Settings

TEST_BANK_KEY = "dGVzdC1vbmx5LWludm9pY2UtYmFuay1rZXktMzJieXQ="  # as tests/conftest.py: never the real key


def server_url() -> str:
    """The test server's URL (with the test database), or "" for SQLite."""
    file_values = {} if config.is_test_run() else dotenv_values(ENV_FILE)  # tests: environment only
    url = os.environ.get("TEST_DATABASE_URL") or file_values.get("TEST_DATABASE_URL")
    if url:
        return url
    name = os.environ.get("TEST_POSTGRES_DB") or file_values.get("TEST_POSTGRES_DB")
    if not name:
        return ""
    return Settings(postgres_db=name).sqlalchemy_url().render_as_string(hide_password=False)


def settings_for_harness(folder: Path, provider: str | None) -> dict[str, str]:
    """What the app runs with during the harness: development mode, no background threads, email
    switched on but captured (evals/harness.py replaces the mailer), and files in a temporary folder.
    `provider`: the AI provider to force ("mock"), or None to keep the one in the settings. A real-model
    run (no provider forced) gets a one-hour job limit, so a slow local model has time to draft every flag;
    a run that still runs short of time is reported INVALID (RUBRIC.md, v1 clarification)."""
    values = {
        "APP_ENV": "development", "POSTGRES_DB": "", "EMAIL_WORKER_ENABLED": "false",
        "AGENT_RUNNER_ENABLED": "false", "RECEIPT_QUEUE_MODE": "inline", "SMTP_HOST": "smtp.example.com",
        "SMTP_FROM": "hourwisely@example.com", "SMTP_USERNAME": "", "SMTP_PASSWORD": "", "INQUIRY_NOTIFY_TO": "",
        "PLATFORM_CONTACT_EMAIL": "", "APP_BASE_URL": "http://localhost:8000", "INVOICE_BANK_KEY": TEST_BANK_KEY,
        "JWT_SECRET": secrets.token_urlsafe(32), "UPLOAD_DIR": str(folder / "uploads"),
        "CHECKPOINT_DB_PATH": str(folder / "ckpt.db"), "MIGRATE_ON_STARTUP": "false",
    }
    if provider:
        values["LLM_PROVIDER"] = provider
    else:
        values["AGENT_JOB_SECONDS"] = "3600"
    return values


@contextmanager
def environment(values: dict[str, str]) -> Iterator[None]:
    """Set these variables for the duration, then put back exactly what was there."""
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    _refresh()
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        _refresh()


def _refresh() -> None:
    config.get_settings.cache_clear()
    db.reset_engine()


class Databases:
    """The template and the per-scenario copies on one server."""

    def __init__(self, url: str = "") -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="hourwisely-evals-"))
        self.url: URL | None = make_url(url) if url else None
        if self.url is not None:
            if self.url.get_backend_name() != "postgresql":
                raise ValueError("The harness runs on PostgreSQL or, without a test server, on SQLite")
            base = self.url.database or ""
            if not base.endswith("_test"):
                raise ValueError("The test database's name must end in '_test'")
            self.prefix = base.removesuffix("_test")
        self.template = self._name("evaltpl")
        self.templates: dict[str | None, str] = {}  # seed moment (None = now) -> template database

    @property
    def is_postgres(self) -> bool:
        return self.url is not None

    def _name(self, part: str) -> str:
        if self.url is None:
            return str(self.folder / f"{part}.db")
        return f"{self.prefix}_{part}_test"

    def url_for(self, name: str) -> str:
        if self.url is None:
            return f"sqlite:///{Path(name).as_posix()}"
        return self.url.set(database=name).render_as_string(hide_password=False)

    def _server(self) -> Engine:
        assert self.url is not None
        return create_engine(self.url, isolation_level="AUTOCOMMIT", connect_args=db.connect_args(self.url))

    def _drop(self, name: str) -> None:
        if self.url is None:
            Path(name).unlink(missing_ok=True)
            return
        engine = self._server()
        try:
            with engine.connect() as conn:
                conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        finally:
            engine.dispose()

    # ------------------------------------------------------------------ the template: migrated and seeded once
    def build_template(self, seed_at: str | None = None) -> None:
        """Migrate a new database the way the deploy does (the app's login, rights and checks), then
        seed the demo companies into it through the app's own login. `seed_at` (UTC): the seed is loaded
        as on that moment (freezegun, in this thread only, before any run), so its dates are fixed."""
        from app.migrations import migrate
        from scripts import db_bootstrap, seed

        if seed_at in self.templates:
            return
        self.template = self._name("evaltpl" if seed_at is None else f"evaltpl{len(self.templates)}")
        self.templates[seed_at] = self.template
        self._drop(self.template)
        if self.url is not None:
            engine = self._server()
            try:
                with engine.connect() as conn:
                    conn.exec_driver_sql(f'CREATE DATABASE "{self.template}"')
            finally:
                engine.dispose()
        with environment({"DATABASE_URL": self.url_for(self.template)}):
            s = config.get_settings()
            with db.admin_engine() as engine:
                if s.app_db_user and self.is_postgres:
                    with engine.begin() as conn:
                        db_bootstrap.bootstrap(conn)
                migrate(engine)
                if s.app_db_user and self.is_postgres:
                    with engine.begin() as conn:
                        problems = db_bootstrap.grant_and_check(conn)
                    if problems:
                        raise RuntimeError("The template database failed its checks: " + "; ".join(problems))
            if seed_at is None:
                seeded = seed.main([])
            else:
                from freezegun import freeze_time
                with freeze_time(seed_at):
                    seeded = seed.main([])
            if seeded != 0:
                raise RuntimeError("Seeding the template database failed")
        _refresh()  # no connection may stay open on a template

    # ------------------------------------------------------------------ one copy per scenario
    @contextmanager
    def copy(self, n: int, seed_at: str | None = None) -> Iterator[str]:
        """A copy of the template seeded at `seed_at`, with the app's settings pointing at it. Dropped
        afterwards."""
        template = self.templates.get(seed_at, self.template)
        name = self._name(f"eval{n}")
        self._drop(name)
        _refresh()
        if self.url is None:
            shutil.copyfile(template, name)
        else:
            engine = self._server()
            try:
                with engine.connect() as conn:
                    conn.exec_driver_sql(f'CREATE DATABASE "{name}" TEMPLATE "{template}"')
            finally:
                engine.dispose()
        try:
            with environment({"DATABASE_URL": self.url_for(name)}):
                yield name
        finally:
            _refresh()
            self._drop(name)

    def close(self) -> None:
        _refresh()
        for template in {self.template, *self.templates.values()}:
            self._drop(template)
        shutil.rmtree(self.folder, ignore_errors=True)


def restricted_login() -> bool:
    """True when the app runs as an ordinary login that row-level security applies to: PostgreSQL, not
    a superuser, no BYPASSRLS. Anything else can't prove company isolation."""
    with db.session_factory()() as s:
        if s.get_bind().dialect.name != "postgresql":
            return False
        superuser, bypass = s.execute(text(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
    return not superuser and not bypass
