"""Company isolation in the application (the first of two layers; PostgreSQL row-level security is
the second). Every database session carries a company scope:

    * a request session (get_db) starts with NO scope. Signing in (security.get_current_user) scopes
      it to the user's company, taken from the user's own database record — never from anything the
      client sends. A request that touches company data without a scope is an error, not a free pass.
    * while scoped, every ORM query on a company-owned table (models.CompanyOwned) is filtered to
      that company, so another company's row is simply "not found" (404, never 403).
    * new company-owned rows get the scope's company_id; a write that would put a row into another
      company is refused.
    * `unscoped(db)` lifts the scope for the few places that must look across companies before a
      company is known (sign-in, loading the token's user). Background work (mail worker, receipt
      reading, scripts) opens its own sessions, which are system sessions and set company_id
      explicitly on every row they create.

The same scope is handed to PostgreSQL at the start of every transaction (and again whenever it
changes mid-transaction), as two transaction-local settings that the row-level security policies
(migration 0013) check:

    app.company_id   the scoped company: only its rows are visible or writable
    app.system       "on" for system sessions and inside `unscoped()`: rows of every company

A request session with no scope sets neither, so PostgreSQL shows it no company rows at all.
"""
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Connection, event, text
from sqlalchemy.orm import ORMExecuteState, Session, SessionTransaction, with_loader_criteria

from app.models import CompanyOwned

_COMPANY = "company_id"
_UNSCOPED = "unscoped"
_REQUEST = "request"
_PLATFORM = "platform"


class NoCompanyScope(RuntimeError):
    """A request touched company data before a company scope was set: a programming error."""


class CrossCompanyWrite(RuntimeError):
    """A scoped session tried to write a row belonging to another company."""


class PlatformSystemMode(RuntimeError):
    """A platform web request tried to turn on the "every company" mode (app.system). Never allowed:
    the platform sees across companies only through the database functions of migration 0035."""


def mark_request(db: Session) -> None:
    """A request session: company data is off limits until it is scoped."""
    db.info[_REQUEST] = True
    _resync(db)


def mark_platform(db: Session) -> None:
    """A platform web request (P7-06a): a request session that may never see every company. It may be
    scoped to ONE company (Add a company, the AI limit); `unscoped` raises."""
    db.info[_REQUEST] = True
    db.info[_PLATFORM] = True
    _resync(db)


def is_platform(db: Session) -> bool:
    return bool(db.info.get(_PLATFORM))


def scope_to_company(db: Session, company_id: int) -> None:
    db.info[_COMPANY] = company_id
    _resync(db)


def company_of(db: Session) -> int | None:
    return db.info.get(_COMPANY)


@contextmanager
def unscoped(db: Session) -> Iterator[Session]:
    """Look across companies for the duration (sign-in lookups only). Writes stay guarded.
    Never on a platform request."""
    if db.info.get(_PLATFORM):
        raise PlatformSystemMode("A platform request may not look across companies")
    previous = db.info.get(_UNSCOPED, False)
    db.info[_UNSCOPED] = True
    _resync(db)
    try:
        yield db
    finally:
        db.info[_UNSCOPED] = previous
        _resync(db)


# ------------------------------------------------------------------ PostgreSQL row-level security
def _database_scope(info: dict) -> tuple[str, str]:
    """(app.company_id, app.system) for a session's current scope."""
    company_id = info.get(_COMPANY)
    system = info.get(_UNSCOPED) or (company_id is None and not info.get(_REQUEST))
    if system and info.get(_PLATFORM):
        raise PlatformSystemMode("A platform request may not turn on the every-company mode")
    return ("" if company_id is None else str(company_id)), ("on" if system else "off")


def _push(info: dict, connection: Connection) -> None:
    if connection.dialect.name != "postgresql":
        return  # SQLite has no row-level security; the ORM filter above is the only layer there
    company_id, system = _database_scope(info)
    connection.execute(text("SELECT set_config('app.company_id', :company_id, true), "
                            "set_config('app.system', :system, true)"),
                       {"company_id": company_id, "system": system})


def _resync(db: Session) -> None:
    """The scope changed: tell an open transaction now (a new one is told in _on_begin)."""
    if db.in_transaction():
        _push(db.info, db.connection())


@event.listens_for(Session, "after_begin")
def _on_begin(session: Session, _transaction: SessionTransaction, connection: Connection) -> None:
    _push(session.info, connection)


def _touches_company_data(state: ORMExecuteState) -> bool:
    return any(issubclass(m.class_, CompanyOwned) for m in state.all_mappers)


@event.listens_for(Session, "do_orm_execute")
def _filter_by_company(state: ORMExecuteState) -> None:
    if not (state.is_select or state.is_update or state.is_delete):
        return
    info = state.session.info
    if info.get(_UNSCOPED):
        return
    company_id = info.get(_COMPANY)
    if company_id is not None:
        state.statement = state.statement.options(with_loader_criteria(
            CompanyOwned, lambda cls: cls.company_id == company_id, include_aliases=True))
    elif info.get(_REQUEST) and _touches_company_data(state):
        raise NoCompanyScope("Company data was queried before the request had a company")


@event.listens_for(Session, "before_flush")
def _stamp_and_guard(session: Session, _ctx: object, _instances: object) -> None:
    company_id = session.info.get(_COMPANY)
    for obj in session.new:
        if isinstance(obj, CompanyOwned) and obj.company_id is None and company_id is not None:
            obj.company_id = company_id
    if company_id is None:
        return
    for obj in (*session.new, *session.dirty, *session.deleted):
        if isinstance(obj, CompanyOwned) and obj.company_id is not None and obj.company_id != company_id:
            raise CrossCompanyWrite(f"{type(obj).__name__} belongs to another company")
