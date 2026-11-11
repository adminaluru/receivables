"""AgentContext: who an agent run is, for which company, and what it may use (Phase 6 Step 3,
P6-01a and P6-13; D-24 decision 2).

Two identities, both inside one company, never the "every company" mode (app.system stays off):

    system run      `system_run(company_id, agent, tools)`: scheduled or event work, e.g. the
                    Deadline guard's nightly run. Acts as `agent:<name>` for that company only, with
                    the admin-level view an admin would have of the company's billing. Not an account:
                    it can't sign in and is never stored as a user.
    delegated run   `delegated_run(person, agent, tools)`: started by a person (the Ask bar). Sees
                    only what that person may see AND what the agent may use. Audit entries record
                    the agent as actor and the person as on_behalf_of.

Each run opens its OWN session on the app's restricted database login (row-level security applies),
scoped to the company before the first query. Every audit entry staged in it carries the run id
(services/audit.AgentStamp).

A run changes no business data: tools only read (Step 4 adds proposals, the one thing a run will
save). Some services do housekeeping when they are read, exactly as when a person opens the same
screen: listing invoices records the ones seen expired for the first time (services/invoices.
record_expiry) and commits that. Such housekeeping is kept, and its audit entries carry the run id.
Anything else left uncommitted when a run ends is rolled back.
"""
import re
import uuid
from collections.abc import Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import session_factory
from app.models import Company, CompanyStatus, Role, User
from app.services.audit import AGENT_STAMP, AgentStamp
from app.tenancy import company_of, mark_request, scope_to_company

_AGENT_NAME = re.compile(r"^[a-z][a-z0-9-]{1,39}$")


class RunNotAllowed(Exception):
    """The run can't start: unknown or inactive company, an account that can't act, a bad agent name."""


class RunClosed(RuntimeError):
    """A tool was called after its run ended."""


@dataclass
class AgentContext:
    db: Session
    company_id: int
    agent: str
    run_id: str
    allowed_tools: frozenset[str]
    person: User | None = None  # the person a delegated run acts for; None = a system run
    _open: bool = field(default=True, repr=False)

    @property
    def label(self) -> str:
        """How the agent appears as the actor in the audit log."""
        return f"agent:{self.agent}"

    @property
    def actor(self) -> User:
        """What a service is given as its actor. Delegated: the person. System: a stand-in for the
        agent with the company's admin view; never added to the database, so it can't be saved."""
        if self.person is not None:
            return self.person
        return User(id=None, company_id=self.company_id, email=self.label, full_name=self.label, role=Role.ADMIN,
                    is_active=True)

    def ensure_open(self) -> None:
        if not self._open:
            raise RunClosed(f"Run {self.run_id} has ended")
        if company_of(self.db) != self.company_id:  # a tool must never move the session to another company
            raise RunNotAllowed(f"Run {self.run_id} lost its company scope")


def _check_agent(agent: str) -> None:
    if not _AGENT_NAME.match(agent):
        raise RunNotAllowed(f"Agent name {agent!r}: lowercase letters, digits and dashes, 2-40 characters")


def _new_run_id(company_id: int, agent: str) -> str:
    """Includes the company, so a run id can never be confused across companies (D-24 decision 4)."""
    return f"c{company_id}-{agent}-{uuid.uuid4().hex[:12]}"


@contextmanager
def _run(company_id: int, agent: str, tools: Iterable[str], person_id: int | None) -> Iterator[AgentContext]:
    _check_agent(agent)
    db = session_factory()()
    ctx: AgentContext | None = None
    try:
        mark_request(db)                  # no company data, and never app.system, until scoped
        scope_to_company(db, company_id)  # before the first query
        company = db.scalar(select(Company).where(Company.id == company_id))
        if company is None or company.status != CompanyStatus.ACTIVE:
            raise RunNotAllowed(f"Company {company_id} is not an active company")
        person = None
        if person_id is not None:
            person = db.scalar(select(User).where(User.id == person_id))  # scoped: only this company's people
            if person is None or not person.is_active or person.must_change_password:
                raise RunNotAllowed("This account can't start an agent run")
        run_id = _new_run_id(company_id, agent)
        db.info[AGENT_STAMP] = AgentStamp(run_id, person.id if person else None, person.email if person else "")
        ctx = AgentContext(db=db, company_id=company_id, agent=agent, run_id=run_id,
                           allowed_tools=frozenset(tools), person=person)
        yield ctx
    finally:
        if ctx is not None:
            ctx._open = False
        db.rollback()  # read-only for now (see the module docstring)
        db.close()


def system_run(company_id: int, agent: str, tools: Iterable[str]) -> AbstractContextManager[AgentContext]:
    """A scheduled or event run of `agent` for one company, limited to `tools`."""
    return _run(company_id, agent, tools, None)


def delegated_run(person: User, agent: str, tools: Iterable[str]) -> AbstractContextManager[AgentContext]:
    """A run started by `person`, inside their company, seeing only what they may see. The person is
    re-read in the run's own scoped session: a stale or foreign object grants nothing."""
    return _run(person.company_id, agent, tools, person.id)
