"""The emergency stop and the agents' status for one company (P6-17 item 1, P6-01c; owner 2026-11-11).

    Stop      the owner or an admin: every agent of the company, or one agent. Takes effect before the
              next job and between tool calls of a running one (AgentContext.ensure_open). When an
              admin presses it, the owner is emailed.
    Restart   only the company's owner here; the platform owner can also restart from the command
              line (scripts/platform_admin.py agents-restart). Starting again is deliberate.
    Platform  the off switch for every company is a database flag, set from the command line
              (platform_settings.agents_off), read on every check: no restart needed.
Every stop and restart is audited.
"""
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.core import budget
from app.agents.core.agents import AGENTS
from app.errors import Forbidden, InvalidInput
from app.models import AuditAction, Company, PlatformSetting, Role, User
from app.schemas import AgentsStatusOut
from app.services import audit, email_outbox

LABEL = "Agents"


def _company(db: Session, company_id: int) -> Company:
    return db.scalar(select(Company).where(Company.id == company_id))


def platform(db: Session) -> PlatformSetting:
    row = db.get(PlatformSetting, 1)
    if row is None:  # created by migration 0034; made here too so a fresh test database has it
        row = PlatformSetting(id=1, agents_off=False, runner_paused=False, updated_by="first use")
        db.add(row)
        db.flush()
    return row


def status(db: Session, actor: User) -> AgentsStatusOut:
    c = _company(db, actor.company_id)
    cap = budget.limit_cents(c)
    pct = budget.percent(db, c)
    return AgentsStatusOut(
        stopped=c.agents_stopped, stopped_agents=sorted(c.agents_stopped_list or []),
        platform_off=bool(db.scalar(select(PlatformSetting.agents_off).where(PlatformSetting.id == 1))),
        daily_time=c.agents_daily_time, agents=sorted(AGENTS), limit_cents=cap,
        spent_cents=round(budget.spent_micros(db, c) / 10_000, 2), percent_used=None if pct is None else round(pct, 1),
        can_restart=actor.role == Role.OWNER)


def _check_agent(agent: str | None) -> None:
    if agent is not None and agent not in AGENTS:
        raise InvalidInput(f"No agent called {agent}")


def stop(db: Session, actor: User, agent: str | None) -> AgentsStatusOut:
    """Stop every agent (agent=None) or one. Owner or admin. Emails the owner when an admin does it."""
    _check_agent(agent)
    c = _company(db, actor.company_id)
    if agent is None:
        c.agents_stopped = True
    else:
        c.agents_stopped_list = sorted({*(c.agents_stopped_list or []), agent})
    what = "every agent" if agent is None else agent
    audit.record_policy(db, actor, AuditAction.AGENTS_STOPPED, LABEL, None, {"stopped": what})
    if actor.role != Role.OWNER:
        owner = db.scalar(select(User).where(User.company_id == c.id, User.role == Role.OWNER, User.is_active.is_(True)))
        if owner is not None:
            when = datetime.now(timezone.utc).strftime("%b %d, %Y %H:%M UTC")
            email_outbox.queue_and_send(
                [owner.email], f"{actor.full_name or actor.email} stopped {what}",
                f"{actor.full_name or actor.email} ({actor.email}) pressed the emergency stop for {what} on {when}.\n\n"
                "No agent job starts while it is on, and a running one stops before its next step. Only you "
                "(the owner) can start agents again, on the Agents settings.", "agents_stopped", company_id=c.id)
    db.commit()
    return status(db, actor)


def restart(db: Session, actor: User, agent: str | None) -> AgentsStatusOut:
    """Start every agent again (agent=None) or one. The company owner only."""
    if actor.role != Role.OWNER:
        raise Forbidden("Only the owner can start agents again")
    _check_agent(agent)
    c = _company(db, actor.company_id)
    if agent is None:
        c.agents_stopped = False
    else:
        c.agents_stopped_list = [a for a in (c.agents_stopped_list or []) if a != agent]
    audit.record_policy(db, actor, AuditAction.AGENTS_RESTARTED, LABEL, None, {"restarted": "every agent" if agent is None else agent})
    db.commit()
    return status(db, actor)


def restart_by_platform(db: Session, company: Company, agent: str | None, by: str) -> None:
    """The platform owner's restart, from the command line (a system session). Audited in the company."""
    if agent is None:
        company.agents_stopped = False
    else:
        company.agents_stopped_list = [a for a in (company.agents_stopped_list or []) if a != agent]
    audit.record_policy(db, f"platform:{by}", AuditAction.AGENTS_RESTARTED, LABEL, None,
                        {"restarted": "every agent" if agent is None else agent}, company_id=company.id)
    db.commit()


def set_platform_switch(db: Session, *, agents_off: bool | None = None, runner_paused: bool | None = None,
                        by: str) -> PlatformSetting:
    row = platform(db)
    if agents_off is not None:
        row.agents_off = agents_off
    if runner_paused is not None:
        row.runner_paused = runner_paused
    row.updated_by, row.updated_at = by, datetime.now(timezone.utc)
    db.commit()
    return row
