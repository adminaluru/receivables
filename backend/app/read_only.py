"""Agent reads never write (owner, 2026-11-18).

While an agent's read tool runs, its session is marked as reading. Two guards then refuse any write:

    * a flush with anything new, changed or deleted in the session;
    * an INSERT, UPDATE or DELETE statement (ORM or plain SQL).

Either one raises WriteDuringRead, so a read that would write fails loudly, in tests and in runs,
instead of changing data. Housekeeping that a person's screen does while reading (for example
recording the first time an invoice is seen expired, services/invoices.record_expiry) checks
`reading()` and is skipped for agent reads: the mail worker and the pages keep doing it.

An agent run's only writes are its proposals and its run log (services/proposals.py, agents/core/runs.py).
"""
import re
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session
from sqlalchemy.sql.elements import TextClause

_FLAG = "agent_read"
_WRITE_SQL = re.compile(r"^\s*(insert|update|delete|merge|truncate|alter|create|drop)\b", re.IGNORECASE)


class WriteDuringRead(RuntimeError):
    """An agent's read tool tried to write to the database."""


def reading(db: Session) -> bool:
    """Whether an agent's read tool is running in this session."""
    return bool(db.info.get(_FLAG))


@contextmanager
def agent_read(db: Session) -> Iterator[None]:
    """Mark the session as reading for the duration of one read tool."""
    if db.new or db.dirty or db.deleted:
        db.flush()  # what the run staged before this read is not the read's write
    before = db.info.get(_FLAG)
    db.info[_FLAG] = True
    try:
        yield
    finally:
        if before is None:
            db.info.pop(_FLAG, None)
        else:
            db.info[_FLAG] = before


@event.listens_for(Session, "before_flush")
def _no_flush_while_reading(session: Session, _context, _instances) -> None:  # noqa: ANN001
    if reading(session) and (session.new or session.dirty or session.deleted):
        names = sorted({type(o).__name__ for o in (*session.new, *session.dirty, *session.deleted)})
        raise WriteDuringRead(f"An agent read tried to write: {', '.join(names)}")


@event.listens_for(Session, "do_orm_execute")
def _no_write_statements_while_reading(state: ORMExecuteState) -> None:
    if not reading(state.session):
        return
    statement = state.statement
    if state.is_insert or state.is_update or state.is_delete or (
            isinstance(statement, TextClause) and _WRITE_SQL.match(statement.text)):
        raise WriteDuringRead("An agent read tried to run a write statement")
