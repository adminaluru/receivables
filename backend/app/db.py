"""Database engine — created ONCE per process (singleton) and reused by every request.

Two logins (see config.py): the app's engine connects as the restricted APP_DB_USER, which can only
read and write rows; schema changes (Alembic) and the server-only scripts use the admin login.
"""
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import URL, Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_admin_login = False


def _create_engine(url: URL) -> Engine:
    is_sqlite = url.get_backend_name() == "sqlite"
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    if is_sqlite:
        # SQLite ignores foreign keys unless asked; WAL lets background tasks write while API reads.
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
    return engine


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        from app import tenancy  # noqa: F401  (registers the company filter on every session)
        s = get_settings()
        _engine = _create_engine(s.sqlalchemy_url() if _admin_login else s.app_sqlalchemy_url())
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
    """A short-lived engine on the admin login, for schema changes (Alembic). Disposed afterwards.
    When there is no separate app login (SQLite, or APP_DB_USER unset) it is the app's own engine."""
    s = get_settings()
    if _admin_login or s.app_sqlalchemy_url() == s.sqlalchemy_url():
        yield get_engine()
        return
    engine = _create_engine(s.sqlalchemy_url())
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
