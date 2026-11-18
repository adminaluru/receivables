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

A run changes no business data. The one thing it saves is a proposal (propose tools, services/
proposals.py), which commits; a person decides on it later. Internal flags set to "act" are
accepted by code at once, through the same accept path. A read tool never writes (app/read_only.py,
owner 2026-11-18): any write during one is refused, and housekeeping a person's screen does while
reading (recording an invoice first seen expired, services/invoices.record_expiry) is skipped for
agent reads; the mail worker and the pages still do it. Anything left uncommitted when a run ends is
rolled back.

Every check before a tool call (ensure_open, Step 5): the run is still open and still in its company;
the job's time limit hasn't passed and the runner hasn't given up on it; and no emergency stop is on
(the platform's off switch, the company's stop, or this agent's stop), read from the database each
time so a stop takes effect between tool calls without a restart. A person's own action that opens a
run (re-checking a proposal's figures when accepting it) skips the stop check: a stop halts agents,
not people.
"""
import re
import threading
import time
import uuid
from collections.abc import Iterable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import clock
from app.db import session_factory
from app.models import Company, CompanyStatus, PlatformSetting, Role, User
from app.services.audit import AGENT_STAMP, AgentStamp
from app.tenancy import company_of, mark_request, scope_to_company

_AGENT_NAME = re.compile(r"^[a-z][a-z0-9-]{1,39}$")


class RunNotAllowed(Exception):
    """The run can't start: unknown or inactive company, an account that can't act, a bad agent name."""


class RunClosed(RuntimeError):
    """A tool was called after its run ended."""


class RunStopped(Exception):
    """An emergency stop is on: the platform's off switch, the company's stop, or this agent's."""


class RunTimedOut(Exception):
    """The job went over its time limit (AGENT_JOB_SECONDS), or the runner gave up waiting for it."""


def stop_reason(db: Session, company_id: int, agent: str) -> str:
    """Why agents may not run now for this company and agent; empty = they may."""
    fresh = {"populate_existing": True}  # never a copy cached earlier in the run: a stop must be seen at once
    if db.scalar(select(PlatformSetting.agents_off).where(PlatformSetting.id == 1)):
        return "Agents are switched off for the whole platform"
    company = db.scalar(select(Company).where(Company.id == company_id).execution_options(**fresh))
    if company is None:
        return "The company is gone"
    if company.agents_stopped:
        return "Agents are stopped for this company"
    if agent in (company.agents_stopped_list or []):
        return f"{agent} is stopped for this company"
    return ""


@dataclass
class AgentContext:
    db: Session
    company_id: int
    agent: str
    run_id: str
    allowed_tools: frozenset[str]
    person: User | None = None  # the person a delegated run acts for; None = a system run
    # Every record a tool returned in this run, as (kind, id): a proposal may only point at these
    # ("records only from this run", P6-17 item 3).
    seen: set[tuple[str, int]] = field(default_factory=set, repr=False)
    # The run had read a free-text field a person typed (P6-12): from then on it may only propose.
    read_untrusted: bool = False
    # Limits and stops (Step 5). deadline: clock.monotonic() after which the job has timed out.
    deadline: float | None = None
    cancelled: threading.Event | None = None  # set by the runner when it gives up on the job
    check_stops: bool = True
    # The run log (P6-14): tool calls, and what the model doorway used.
    steps: list[dict] = field(default_factory=list, repr=False)
    provider: str = ""
    model: str = ""
    prompt_version: str = ""
    model_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_micros: int = 0
    ai_limit_reached: bool = False  # the doorway refused a call: the run ends as over_budget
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

    def note_seen(self, result: Any) -> None:
        _collect(result, self.seen)

    def trace(self, tool: str, args: dict, outcome: str, error: str, started: float) -> None:
        """One step of the run's trace (written to agent_run_steps by the runner)."""
        self.steps.append({"step": len(self.steps) + 1, "tool": tool, "input": args, "outcome": outcome,
                           "error": error[:2000], "duration_ms": int((time.perf_counter() - started) * 1000),
                           "created_at": datetime.now(timezone.utc)})

    def ensure_open(self) -> None:
        if not self._open:
            raise RunClosed(f"Run {self.run_id} has ended")
        if company_of(self.db) != self.company_id:  # a tool must never move the session to another company
            raise RunNotAllowed(f"Run {self.run_id} lost its company scope")
        if (self.cancelled is not None and self.cancelled.is_set()) or (
                self.deadline is not None and clock.monotonic() > self.deadline):
            raise RunTimedOut("timed out")
        if self.check_stops:
            why = stop_reason(self.db, self.company_id, self.agent)
            if why:
                raise RunStopped(why)


# Result models whose `id` names a record of another kind than their class name says.
_KIND_OF_MODEL = {"InvoiceOut": "invoice", "InvoiceDetailOut": "invoice", "PartyOut": "party", "ContactOut": "contact",
                  "PoOut": "po", "ClientApprovalOut": "client_approval", "TimesheetReview": "timesheet",
                  "TimesheetHistoryRow": "timesheet", "MyAssignmentOut": "assignment"}


def _kind(model: BaseModel) -> str:
    name = type(model).__name__
    if name in _KIND_OF_MODEL:
        return _KIND_OF_MODEL[name]
    base = name.removesuffix("Out")
    return re.sub(r"(?<!^)(?=[A-Z])", "_", base).lower()


def _collect(value: Any, seen: set[tuple[str, int]]) -> None:
    """Every (kind, id) in a tool's result: each model's own id, and every `<kind>_id` field."""
    if isinstance(value, BaseModel):
        for name, item in value:
            if isinstance(item, int) and not isinstance(item, bool):
                if name == "id":
                    seen.add((_kind(value), item))
                elif name.endswith("_id"):
                    seen.add((name.removesuffix("_id"), item))
            else:
                _collect(item, seen)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect(item, seen)


def _check_agent(agent: str) -> None:
    if not _AGENT_NAME.match(agent):
        raise RunNotAllowed(f"Agent name {agent!r}: lowercase letters, digits and dashes, 2-40 characters")


def new_run_id(company_id: int, agent: str) -> str:
    """Includes the company, so a run id can never be confused across companies (D-24 decision 4)."""
    return f"c{company_id}-{agent}-{uuid.uuid4().hex[:12]}"


@contextmanager
def _run(company_id: int, agent: str, tools: Iterable[str], person_id: int | None, *, run_id: str | None = None,
         seconds: float | None = None, cancelled: threading.Event | None = None,
         check_stops: bool = True) -> Iterator[AgentContext]:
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
        run_id = run_id or new_run_id(company_id, agent)
        db.info[AGENT_STAMP] = AgentStamp(run_id, person.id if person else None, person.email if person else "")
        ctx = AgentContext(db=db, company_id=company_id, agent=agent, run_id=run_id,
                           allowed_tools=frozenset(tools), person=person, cancelled=cancelled,
                           deadline=None if seconds is None else clock.monotonic() + seconds, check_stops=check_stops)
        yield ctx
    finally:
        if ctx is not None:
            ctx._open = False
        db.rollback()  # anything not committed (see the module docstring)
        db.close()


def system_run(company_id: int, agent: str, tools: Iterable[str], *, run_id: str | None = None,
               seconds: float | None = None,
               cancelled: threading.Event | None = None) -> AbstractContextManager[AgentContext]:
    """A scheduled or event run of `agent` for one company, limited to `tools`. The runner passes the
    run id it logged, the job's time limit, and an event it sets when it gives up on the job."""
    return _run(company_id, agent, tools, None, run_id=run_id, seconds=seconds, cancelled=cancelled)


def delegated_run(person: User, agent: str, tools: Iterable[str], *,
                  check_stops: bool = True) -> AbstractContextManager[AgentContext]:
    """A run started by `person`, inside their company, seeing only what they may see. The person is
    re-read in the run's own scoped session: a stale or foreign object grants nothing.
    `check_stops=False` only for a person's own action (re-checking figures when accepting)."""
    return _run(person.company_id, agent, tools, person.id, check_stops=check_stops)
