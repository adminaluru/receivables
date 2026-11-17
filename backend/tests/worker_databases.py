"""One PostgreSQL database per pytest-xdist worker (P6-19).

With `pytest -n N`, worker gw0 runs its tests on <db>_gw0_test, gw1 on <db>_gw1_test, and so on, where
<db>_test is the test database the settings name (TEST_DATABASE_URL / TEST_POSTGRES_DB). Inside a
worker nothing else changes: before each test every table is dropped and all migrations run from
empty, on that worker's own database.

A worker's database is made when the worker starts and dropped when it ends:
    * only names ending in "_test" are ever created or dropped (refused in code);
    * a new database doesn't carry the test database's own settings, so its CONNECT grants and its
      ALTER DATABASE / ALTER ROLE ... IN DATABASE settings are copied onto it;
    * the app's restricted login (APP_DB_USER) gets its default rights there, as scripts/migrate.py
      gives them (db_bootstrap.bootstrap), so the app under test still connects as that login;
    * a leftover from a run that crashed is dropped first. DROP ... WITH (FORCE) is only a fallback,
      logged each time it is needed.
The test database itself is never dropped: the run's advisory lock lives there (conftest.py).
"""
import logging
import os
import re
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

log = logging.getLogger("tests.worker_databases")


def require_test_name(name: str) -> str:
    """Every database created or dropped here must be a plain name ending in _test."""
    if not name or not name.endswith("_test") or not name.replace("_", "").isalnum():
        raise RuntimeError(f"Refusing to touch database {name!r}: only plain names ending in '_test'")
    return name


def worker_name(name: str, worker: str) -> str:
    """hourwise_test -> hourwise_gw0_test (also for roles: hw_owner_test -> hw_owner_gw0_test)."""
    if not worker:
        return name
    if not name.endswith("_test"):
        raise RuntimeError(f"{name!r} must end in '_test'")
    return f"{name.removesuffix('_test')}_{worker}_test"


@contextmanager
def pointing_at(url: str) -> Iterator[None]:
    """The app's settings point at `url` (DATABASE_URL) for the duration, then back."""
    from app import config, db
    saved = {k: os.environ.get(k) for k in ("DATABASE_URL", "POSTGRES_DB")}
    os.environ["DATABASE_URL"], os.environ["POSTGRES_DB"] = url, ""
    config.get_settings.cache_clear()
    db.reset_engine()
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        config.get_settings.cache_clear()
        db.reset_engine()


def bootstrap_app_login(url: str) -> None:
    """The app's restricted login and its default rights on the database at `url`, the way
    scripts/migrate.py does it before migrating. Nothing to do without APP_DB_USER."""
    from app import db
    from app.config import get_settings
    from scripts import db_bootstrap
    with pointing_at(url):
        if not get_settings().app_db_user:
            return
        with db.admin_engine() as engine, engine.begin() as conn:
            db_bootstrap.bootstrap(conn)


LEFTOVER = re.compile(r"^[a-z0-9_]+_gw[0-9]+(_[a-z0-9]+)*_test$")  # hourwise_gw0_test, hw_owner_gw3_test, ...


def remove_leftovers(base_url: str) -> list[str]:
    """Drop every worker database and role (named *_gw<N>*_test) a crashed or interrupted parallel run
    left behind. Called at the start of a run, while it holds the lock, so no other run is using them.
    Databases first (a role can't be dropped while it owns one). Returns what was removed."""
    from app import db
    base = make_url(base_url)
    server = create_engine(base, isolation_level="AUTOCOMMIT", connect_args=db.connect_args(base))
    removed: list[str] = []
    try:
        with server.connect() as conn:
            names = [r[0] for r in conn.execute(text("SELECT datname FROM pg_database ORDER BY 1"))]
            roles = [r[0] for r in conn.execute(text("SELECT rolname FROM pg_roles ORDER BY 1"))]
        for name in names:
            if LEFTOVER.match(name) and name != base.database:
                require_test_name(name)
                with server.connect() as conn:
                    conn.exec_driver_sql(f'ALTER DATABASE "{name}" WITH IS_TEMPLATE false')
                    conn.exec_driver_sql(f'DROP DATABASE "{name}" WITH (FORCE)')
                removed.append(f"database {name}")
        for role in roles:
            if LEFTOVER.match(role):
                with server.connect() as conn:
                    conn.exec_driver_sql(f'DROP ROLE "{role}"')
                removed.append(f"role {role}")
    finally:
        server.dispose()
    if removed:
        log.warning("Removed what an earlier parallel run left behind: %s", ", ".join(removed))
    return removed


class WorkerDatabase:
    """This worker's own database, beside the test database at `base_url`."""

    def __init__(self, base_url: str, worker: str) -> None:
        from app import db
        self.base = make_url(base_url)
        self.name = require_test_name(worker_name(require_test_name(self.base.database or ""), worker))
        self.url = self.base.set(database=self.name).render_as_string(hide_password=False)
        self.server: Engine = create_engine(self.base, isolation_level="AUTOCOMMIT",
                                            connect_args=db.connect_args(self.base))

    def create(self) -> str:
        """Make the database (dropping a leftover first), with the test database's settings and the
        app login's rights. Returns its URL."""
        with self.server.connect() as conn:
            grants = [(r.grantee, r.privilege) for r in conn.execute(text(
                "SELECT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(r.rolname) END AS grantee, "
                "a.privilege_type AS privilege FROM pg_database d CROSS JOIN LATERAL aclexplode(d.datacl) a "
                "LEFT JOIN pg_roles r ON r.oid = a.grantee WHERE d.datname = current_database()"))]
            has_acl = conn.execute(text(
                "SELECT datacl IS NOT NULL FROM pg_database WHERE datname = current_database()")).scalar()
            settings = [(r.role, list(r.setconfig)) for r in conn.execute(text(
                "SELECT CASE WHEN s.setrole = 0 THEN NULL ELSE quote_ident(r.rolname) END AS role, s.setconfig "
                "FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase "
                "LEFT JOIN pg_roles r ON r.oid = s.setrole WHERE d.datname = current_database()"))]
        self.drop()
        self._sql(f'CREATE DATABASE "{self.name}"')
        if has_acl:
            self._sql(f'REVOKE ALL ON DATABASE "{self.name}" FROM PUBLIC')
            for grantee, privilege in grants:
                self._sql(f'GRANT {privilege} ON DATABASE "{self.name}" TO {grantee}')
        for role, config in settings:
            for item in config:
                key, _, value = item.partition("=")
                quoted = "'" + value.replace("'", "''") + "'"
                target = f'ROLE {role} IN DATABASE "{self.name}"' if role else f'DATABASE "{self.name}"'
                self._sql(f"ALTER {target} SET {key} = {quoted}")
        bootstrap_app_login(self.url)
        return self.url

    def drop(self) -> None:
        require_test_name(self.name)
        with self.server.connect() as conn:
            if not conn.execute(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": self.name}).scalar():
                return
        try:
            self._sql(f'DROP DATABASE "{self.name}"')
        except DBAPIError as exc:
            if "being accessed by other users" not in str(exc):
                raise
            log.warning("Test database %s was still in use: dropped WITH (FORCE)", self.name)
            self._sql(f'DROP DATABASE "{self.name}" WITH (FORCE)')

    def close(self) -> None:
        try:
            self.drop()
        finally:
            self.server.dispose()

    def _sql(self, statement: str) -> None:
        with self.server.connect() as conn:
            conn.exec_driver_sql(statement)
