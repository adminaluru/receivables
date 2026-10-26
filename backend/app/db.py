"""Database engine — created ONCE per process (singleton) and reused by every request."""
from collections.abc import Iterator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        from app import tenancy  # noqa: F401  (registers the company filter on every session)
        url = get_settings().sqlalchemy_url()
        is_sqlite = url.get_backend_name() == "sqlite"
        connect_args = {"check_same_thread": False} if is_sqlite else {}
        _engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
        if is_sqlite:
            # SQLite ignores foreign keys unless asked; WAL lets background tasks write while API reads.
            @event.listens_for(_engine, "connect")
            def _sqlite_pragmas(dbapi_conn, _record):  # noqa: ANN001
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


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
