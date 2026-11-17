"""Database engine — created ONCE per process (singleton) and reused by every request.

Two logins (see config.py): the app's engine connects as the restricted APP_DB_USER, which can only
read and write rows; schema changes (Alembic) and the server-only scripts use the admin login.

Admin-login connections open with app.system = on, so row-level security lets them see every company.
That matters wherever the admin login is not a superuser but owns the tables (Azure Flexible Server):
FORCE ROW LEVEL SECURITY applies to the owner too, and without it the seed reset's DELETEs would
quietly remove nothing. ORM transactions still set their own scope (tenancy.py), and the app's own
engine never gets it.
"""
import ssl
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import URL, Engine, create_engine, event, make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import TEST_RUN_FLAG, get_settings, is_test_run


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_admin_login = False


# Sent in the connection's startup packet (like PGOPTIONS for pg_dump), so it is the connection's own
# default: no ROLLBACK, RESET or pool reset can undo it.
_ADMIN_STARTUP = {"options": "-c app.system=on"}


def ssl_context() -> ssl.SSLContext | None:
    """POSTGRES_SSLMODE as pg8000 wants it (see config.py for what each mode means)."""
    s = get_settings()
    if s.postgres_sslmode == "disable":
        return None
    if s.postgres_sslmode == "require":
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        return context
    return ssl.create_default_context(cafile=s.postgres_sslrootcert)  # verify-full: certificate and name


def connect_args(url: URL, admin: bool = False) -> dict:
    """What every new connection is opened with: encryption, and system mode for the admin login."""
    if url.get_backend_name() == "sqlite":
        return {"check_same_thread": False}
    args: dict = {}
    context = ssl_context()
    if context is not None:
        args["ssl_context"] = context
    if admin:
        args["startup_params"] = _ADMIN_STARTUP
    return args


class NotATestDatabase(RuntimeError):
    """A test run tried to open a database whose name doesn't end in "_test"."""


def refuse_unless_test_database(url: URL | str) -> None:
    """In a test run (HOURWISELY_TEST_RUN=1) only *_test databases may be opened: the tests drop
    tables. The name is read from the parsed address, so a query string (?sslmode=...) can neither
    trip nor bypass the check. SQLite test databases are throwaway files in a temporary folder."""
    if not is_test_run():
        return
    parsed = make_url(url) if isinstance(url, str) else url
    if parsed.get_backend_name() == "sqlite":
        return
    name = parsed.database or ""
    if not name.endswith("_test"):
        raise NotATestDatabase(
            f"Test run ({TEST_RUN_FLAG}=1): refusing to open the database {name!r}. Only databases whose "
            "name ends in '_test' may be used by tests.")


def _create_engine(url: URL, admin: bool = False) -> Engine:
    refuse_unless_test_database(url)
    is_sqlite = url.get_backend_name() == "sqlite"
    pool = {}
    if not is_sqlite:
        s = get_settings()
        pool = {"pool_size": s.db_pool_size, "max_overflow": s.db_max_overflow}
    engine = create_engine(url, connect_args=connect_args(url, admin), pool_pre_ping=True, **pool)
    if is_sqlite:
        # SQLite ignores foreign keys unless asked; WAL lets background tasks write while API reads.
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    return engine


def admin_engine_for(url: URL) -> Engine:
    """An admin-login engine on another database of the same server (backup checks). The caller disposes it."""
    return _create_engine(url, admin=True)


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        from app import tenancy  # noqa: F401  (registers the company filter on every session)
        s = get_settings()
        _engine = _create_engine(s.sqlalchemy_url(), admin=True) if _admin_login else _create_engine(s.app_sqlalchemy_url())
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def use_admin_login() -> None:
    """For the server-only scripts (run by a person on the host): this process's engine uses the
    admin login instead of APP_DB_USER. Call before the first database access."""
    global _admin_login
    _admin_login = True
    reset_engine()


@contextmanager
def admin_engine() -> Iterator[Engine]:
    """A short-lived engine on the admin login, for schema changes (Alembic) and the seed reset, with
    app.system = on. Disposed afterwards. When there is no separate app login (SQLite, or APP_DB_USER
    unset: development only, see main.database_login_problems) it is the app's own engine, unchanged."""
    s = get_settings()
    if _admin_login or s.app_sqlalchemy_url() == s.sqlalchemy_url():
        yield get_engine()
        return
    engine = _create_engine(s.sqlalchemy_url(), admin=True)
    try:
        yield engine
    finally:
        engine.dispose()


def session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _session_factory is not None
    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed. It sees no company data until
    sign-in scopes it to the user's company (app/tenancy.py)."""
    from app.tenancy import mark_request

    db = session_factory()()
    mark_request(db)
    try:
        yield db
    finally:
        db.close()


def reset_engine() -> None:
    """Test helper: drop the singleton so a new DATABASE_URL takes effect."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine, _session_factory = None, None
