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
"""
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.models import CompanyOwned

_COMPANY = "company_id"
_UNSCOPED = "unscoped"
_REQUEST = "request"


class NoCompanyScope(RuntimeError):
    """A request touched company data before a company scope was set: a programming error."""


class CrossCompanyWrite(RuntimeError):
    """A scoped session tried to write a row belonging to another company."""


def mark_request(db: Session) -> None:
    """A request session: company data is off limits until it is scoped."""
    db.info[_REQUEST] = True


def scope_to_company(db: Session, company_id: int) -> None:
    db.info[_COMPANY] = company_id


def company_of(db: Session) -> int | None:
    return db.info.get(_COMPANY)


@contextmanager
def unscoped(db: Session) -> Iterator[Session]:
    """Look across companies for the duration (sign-in lookups only). Writes stay guarded."""
    previous = db.info.get(_UNSCOPED, False)
    db.info[_UNSCOPED] = True
    try:
        yield db
    finally:
        db.info[_UNSCOPED] = previous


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
