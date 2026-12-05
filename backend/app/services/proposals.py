"""Agent proposals (Phase 6 Step 4, P6-01b): the one thing an agent run saves, and how a person
decides on it. D-24 decisions 1 and 2, D-25 numbers, the owner's Step 4 review (2026-11-10).

Creating (from a propose tool, inside a run): every check runs before a person sees anything.
    * the action isn't switched off (agent_autonomy), and the agent is under 50 proposals today;
    * the record it's about, its evidence, the client and every recipient were read in THIS run,
      and the recipients are active contacts of that client (by contact id, never an address);
    * every placeholder has a fact; the AI wrote no digit outside a placeholder; each fact is read
      through a tool this run may use;
    * output checks (agents/core/checks.py) on the text as it will be sent;
    * the contact limits (services/contact_limits.py) for a chasing email;
    * at most one per agent + action + record + recipients + day (a database rule). The Deadline
      guard's flags are keyed by their STEP instead of the day (N days left, 1 day, overdue, an
      ageing bucket): one per record per step, so a rejected flag comes back only at the next step.
      A flag closed as resolved never blocks a new one (the unique index leaves closed rows out).
    With "act" (only internal flags, never in the demo), code accepts it at once through the
    same path as a person.

Closing (Step 7): a flag that stops being true is closed with the reason "resolved", by the agent's
daily re-check or when a person tries to accept it (the agent's `no_longer_true` check).

Accepting (a person, or "act"): expiry, whether it is still true, the data (every fact fetched again as the accepting
person; any change refuses it), the recipients and the output checks are checked again. Then one
guarded update moves it from proposed to accepted, so a double click or two admins at once carry
it out once. A client email then WAITS for the client's daily send (services/daily_messages.py,
P6-18): it is combined with the contact's other waiting items, and held there while a contact is
at the limit, so accepting never fails on the limit ("combined, not blocked", D-25). sends_at says
when it goes; applied_at is set when it went out. A given-up email marks it failed
(services/email_outbox).
"""
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import clock
from app import email_kinds
from app.agents.core import autonomy, checks, placeholders
from app.agents.core.placeholders import Fact, PlaceholderError
from app.errors import Conflict, InvalidInput, NotFound
from app.models import (
    AgentProposal, AgentRun, AgentRunStep, AuditAction, Company, Party, PartyContact, ProposalAction, ProposalStatus,
    PurchaseOrder, RunStatus, User,
)
from app.schemas import AgentNoteOut, AgentProposalOut, ProposalAcceptIn, ProposalFactOut, ProposalRecipientOut, ProposalRejectIn
from app.services import audit, client_emails, contact_limits, daily_messages
from app.services.policies import company_today
from app.timeutil import as_utc

EXPIRES_AFTER = timedelta(days=7)
PER_AGENT_PER_DAY = 50
# Only these agents' internal flags are keyed by step instead of by day (owner, Step 7 review).
STEP_KEYED_AGENTS = frozenset({"deadline-guard"})


class ProposalRefused(Exception):
    """The proposal was not saved: the reason says which check stopped it."""


class CapReached(ProposalRefused):
    """The agent already made PER_AGENT_PER_DAY proposals today: the run can stop proposing."""


class EvidenceRef(BaseModel):
    kind: str = Field(max_length=40)
    id: int = Field(ge=1)


class ProposalDraft(BaseModel):
    """What a propose tool hands in. The text may only hold numbers through placeholders."""
    action: Literal["internal_flag", "client_email"]
    target_kind: str = Field(max_length=40, pattern=r"^[a-z][a-z_]*$")
    target_id: int = Field(ge=1)
    party_id: int | None = Field(default=None, ge=1)
    message_type: Literal["po_request", "approval_request", "invoice_submission", "payment_reminder"] | None = None
    recipient_contact_ids: list[int] = Field(default_factory=list, max_length=10)
    subject: str = Field(default="", max_length=300)
    body: str = Field(max_length=10000)
    facts: dict[str, Fact] = Field(default_factory=dict, max_length=30)
    evidence: list[EvidenceRef] = Field(default_factory=list, max_length=30)
    deadline: datetime | None = None
    # When it expires: "default" = after EXPIRES_AFTER, or at the deadline if sooner; "at_deadline" =
    # exactly at the deadline, however far; "never" = no expiry. The last two: internal flags only.
    expires: Literal["default", "at_deadline", "never"] = "default"
    # The Deadline guard's step ("7", "1", "overdue", "aging-30", "po-end"): its dedupe key uses this
    # instead of the day. Internal flags of STEP_KEYED_AGENTS only.
    step: str | None = Field(default=None, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    # Why the text is the app's fixed sentence, not an AI draft ("" = the AI wrote it). Shown as
    # "standard wording" in the inbox, so rules-engine text is never presented as AI writing.
    standard_wording: Literal["", "checks_failed_twice", "ai_limit_reached", "time_limit_reached", "no_ai_provider",
                              "demo_standard_wording"] = ""

    @model_validator(mode="after")
    def _shape(self) -> "ProposalDraft":
        if self.action == ProposalAction.CLIENT_EMAIL:
            if self.party_id is None or self.message_type is None or not self.recipient_contact_ids:
                raise ValueError("A client email needs the client, its message type and at least one recipient")
            if self.expires != "default" or self.step is not None:
                raise ValueError("A client email always expires after 7 days (or at its deadline) and is keyed by day")
        elif self.recipient_contact_ids or self.message_type:
            raise ValueError("An internal flag has no recipients or message type")
        if self.expires == "at_deadline" and self.deadline is None:
            raise ValueError("Expiring at the deadline needs a deadline")
        if self.expires == "never" and self.deadline is not None:
            raise ValueError("A proposal that never expires has no deadline")
        return self


# ------------------------------------------------------------------ helpers
def _now() -> datetime:
    return clock.now()


def _day_start(db: Session, company_id: int, today: date) -> datetime:
    zone = ZoneInfo(db.scalar(select(Company.time_zone).where(Company.id == company_id)) or "UTC")
    return datetime.combine(today, datetime.min.time(), zone).astimezone(timezone.utc)


def _category(p: AgentProposal | ProposalDraft) -> str:
    return email_kinds.CLIENT_MESSAGE_CATEGORY[p.message_type] if p.message_type else email_kinds.TRANSACTIONAL


def _recipients(db: Session, party_id: int | None, ids: list[int]) -> list[PartyContact]:
    """The recipients as active contacts of this client with an email; refused otherwise."""
    if not ids:
        return []
    rows = {c.id: c for c in db.scalars(select(PartyContact).where(PartyContact.id.in_(ids))).all()}
    out = []
    for cid in ids:
        c = rows.get(cid)
        if c is None or c.party_id != party_id or not c.active or not c.email:
            raise ProposalRefused(f"Contact {cid} is not an active contact of this client with an email address")
        out.append(c)
    return out


def _other_party_names(db: Session, party_id: int | None) -> list[str]:
    """Every other client's names: an email to one client must never name another."""
    if party_id is None:
        return []
    own = db.get(Party, party_id)
    related = {party_id, *([own.parent_party_id] if own and own.parent_party_id else [])}
    out = []
    for p in db.scalars(select(Party)).all():
        if p.id in related or p.parent_party_id == party_id:
            continue
        out += [p.name, *([p.legal_name] if p.legal_name and p.legal_name != p.name else [])]
    return out


def _values(facts: dict) -> dict[str, tuple[Any, str]]:
    """{placeholder: (value, format)}. A fact counted from today gets today's number."""
    now = _now()
    return {name: (placeholders.counted_now(f, now) if f.get("counted") else f["value"], f["format"])
            for name, f in facts.items()}


def _check_text(db: Session, p: AgentProposal | ProposalDraft, agent: str, subject: str, body: str,
                facts: dict) -> tuple[str, str]:
    """The text as it will be sent (placeholders filled), after the output checks."""
    try:
        subject_out, body_out = placeholders.fill(subject, _values(facts)), placeholders.fill(body, _values(facts))
    except PlaceholderError as exc:
        raise ProposalRefused(str(exc)) from None
    to_client = p.action == ProposalAction.CLIENT_EMAIL
    try:
        checks.check(agent, subject=subject_out, body=body_out, to_client=to_client,
                     other_party_names=_other_party_names(db, p.party_id) if to_client else ())
    except checks.OutputCheckFailed as exc:
        raise ProposalRefused(str(exc)) from None
    return subject_out, body_out


def _dedupe_key(agent: str, d: ProposalDraft, today: date) -> str:
    """agent|action|record|people|day; a step-keyed flag ends in step:<step> instead of the day."""
    if d.step is not None:
        return step_key(agent, d.action, d.target_kind, d.target_id, d.step)
    people = "-".join(str(i) for i in sorted(set(d.recipient_contact_ids)))
    return f"{agent}|{d.action}|{d.target_kind}:{d.target_id}|{people}|{today.isoformat()}"


def step_key(agent: str, action: str, target_kind: str, target_id: int, step: str) -> str:
    """The dedupe key of a step-keyed proposal (no recipients: internal flags only), so an agent can
    see before drafting that a step was already raised."""
    return f"{agent}|{action}|{target_kind}:{target_id}||step:{step}"


def step_of(p: AgentProposal) -> str | None:
    """A step-keyed proposal's step, from its key."""
    _, sep, step = p.dedupe_key.rpartition("|step:")
    return step.split("|closed:")[0] if sep else None


def _expires_at(d: ProposalDraft, now: datetime) -> datetime | None:
    if d.expires == "never":
        return None
    if d.expires == "at_deadline":
        deadline = as_utc(d.deadline)
        if deadline <= now:
            raise ProposalRefused("Its deadline has already passed")
        return deadline
    expires = now + EXPIRES_AFTER
    if d.deadline is not None and now < as_utc(d.deadline) < expires:
        expires = as_utc(d.deadline)
    return expires


# ------------------------------------------------------------------ creating (inside an agent run)
def create(ctx, draft: ProposalDraft) -> AgentProposalOut:  # ctx: app.tools.AgentContext
    """Save a proposal after every check, or raise ProposalRefused. Commits."""
    from app.tools.registry import ToolInputError, ToolRefused, call

    ctx.ensure_open()
    if draft.step is not None and ctx.agent not in STEP_KEYED_AGENTS:
        raise ProposalRefused(f"{ctx.label} keys its proposals by day, not by step")
    db, now = ctx.db, _now()
    today = company_today(db, ctx.company_id)
    level = autonomy.level(db, draft.action, today, agent=ctx.agent)
    if level == autonomy.OFF:
        raise ProposalRefused(f"{draft.action} is switched off for agents in this company")
    made_today = db.scalar(select(func.count(AgentProposal.id)).where(
        AgentProposal.agent == ctx.agent, AgentProposal.proposed_at >= _day_start(db, ctx.company_id, today)))
    if made_today >= PER_AGENT_PER_DAY:
        raise CapReached(f"{ctx.label} already made {PER_AGENT_PER_DAY} proposals today")

    # Records only from this run.
    needed = [(draft.target_kind, draft.target_id), *((e.kind, e.id) for e in draft.evidence)]
    if draft.party_id is not None:
        needed.append(("party", draft.party_id))
    needed += [("contact", cid) for cid in draft.recipient_contact_ids]
    unseen = [f"{k} {i}" for k, i in needed if (k, i) not in ctx.seen]
    if unseen:
        raise ProposalRefused(f"Not read in this run: {', '.join(unseen)}")
    _recipients(db, draft.party_id, draft.recipient_contact_ids)

    # Numbers only through placeholders, each read through a tool this run may use.
    if placeholders.stray_digits(draft.subject) or placeholders.stray_digits(draft.body):
        raise ProposalRefused("The text has a number outside a placeholder: numbers must come from facts")
    used = placeholders.names(draft.subject) | placeholders.names(draft.body)
    missing = used - set(draft.facts)
    if missing:
        raise ProposalRefused(f"No fact for {', '.join(sorted(missing))}")
    facts = {}
    # Every fact given is fetched and kept, used in the text or not: accepting compares them all (a
    # changed deadline refuses a flag that only says "3 days left").
    for name in sorted(draft.facts):
        f = draft.facts[name]
        try:
            result = call(ctx, f.tool, f.args)
            value = placeholders.extract(result, f.path)
            kept = {**f.model_dump(), "value": value}
            if f.counted:
                date.fromisoformat(str(value)[:10])  # a counted fact stores the date it counts from
                kept["zone"] = str(placeholders.extract(result, f.zone_path))
                placeholders.counted_now(kept, _now())  # a real time zone
        except (ToolRefused, ToolInputError, PlaceholderError, NotFound) as exc:
            raise ProposalRefused(f"Fact {name}: {exc}") from None
        except (ValueError, KeyError) as exc:  # not a date, or not a time zone
            raise ProposalRefused(f"Fact {name}: can't be counted from today ({exc})") from None
        facts[name] = kept
    _check_text(db, draft, ctx.agent, draft.subject, draft.body, facts)
    if draft.action == ProposalAction.CLIENT_EMAIL:
        try:
            contact_limits.check_agent(db, ctx.company_id, draft.recipient_contact_ids, _category(draft), now)
        except contact_limits.LimitReached as exc:
            raise ProposalRefused(f"Held back: {exc}") from None

    expires = _expires_at(draft, now)
    p = AgentProposal(
        company_id=ctx.company_id, run_id=ctx.run_id, agent=ctx.agent, action=draft.action,
        message_type=draft.message_type or "", target_kind=draft.target_kind, target_id=draft.target_id,
        party_id=draft.party_id, recipient_contact_ids=list(draft.recipient_contact_ids), subject=draft.subject,
        body=draft.body, facts=facts, evidence=[e.model_dump() for e in draft.evidence],
        on_behalf_of_id=ctx.person.id if ctx.person else None, dedupe_key=_dedupe_key(ctx.agent, draft, today),
        read_untrusted=ctx.read_untrusted, standard_wording=draft.standard_wording,
        status=ProposalStatus.PROPOSED, proposed_at=now, expires_at=expires)
    try:
        with db.begin_nested():
            db.add(p)
            db.flush()
    except IntegrityError:
        if draft.step is not None:
            raise ProposalRefused(f"The same flag was already raised at this step ({draft.step})") from None
        raise ProposalRefused("The same proposal was already made today") from None

    reaches_client = draft.action == ProposalAction.CLIENT_EMAIL
    # A run that read text a person typed may only propose (P6-12): never act on it.
    if level == autonomy.ACT and autonomy.may_act(draft.action, reaches_client) and not ctx.read_untrusted:
        _carry_out(db, p, ctx.label, None, ctx.company_id, subject=p.subject, body=p.body, edited=False)
    else:
        db.commit()
    return out(db, p)


# ------------------------------------------------------------------ deciding (a person)
def _get(db: Session, proposal_id: int) -> AgentProposal:
    p = db.scalar(select(AgentProposal).where(AgentProposal.id == proposal_id))
    if p is None:
        raise NotFound("Proposal not found")
    return p


def _expire_due(db: Session, now: datetime) -> int:
    """Proposals nobody answered in time become expired (the guarded update can't touch a decided one).
    One with no expiry (NULL) never matches. The database compares the times ("fetch"): the ORM's
    own Python check would compare SQLite's naive times with an aware `now` and fail."""
    result = db.execute(update(AgentProposal)
                        .where(AgentProposal.status == ProposalStatus.PROPOSED, AgentProposal.expires_at.is_not(None),
                               AgentProposal.expires_at <= now)
                        .values(status=ProposalStatus.EXPIRED, decided_at=now)
                        .execution_options(synchronize_session="fetch"))
    return result.rowcount or 0


def _expired(p: AgentProposal, now: datetime) -> bool:
    return p.expires_at is not None and as_utc(p.expires_at) <= now


def close_resolved(db: Session, p: AgentProposal, why: str = "") -> bool:
    """Close an open proposal that is no longer true: status closed, reason resolved, and `why` in
    plain words (e.g. "the invoice was submitted") in the error column. One guarded update: False
    when it was already decided. Doesn't commit."""
    won = db.execute(update(AgentProposal)
                     .where(AgentProposal.id == p.id, AgentProposal.status == ProposalStatus.PROPOSED)
                     .values(status=ProposalStatus.CLOSED, decision_reason=ProposalStatus.RESOLVED,
                             decided_at=_now(), decided_by_email=f"agent:{p.agent}", error=why)
                     .execution_options(synchronize_session=False))
    return won.rowcount == 1


def no_longer_true(db: Session, p: AgentProposal) -> str | None:
    """Why this proposal's condition no longer holds, from its agent's own check; None = still true,
    or its agent has no such check."""
    from app.agents.core.agents import AGENTS
    agent = AGENTS.get(p.agent)
    check = agent.no_longer_true if agent else None
    return check(db, p) if check else None


def _refetch(actor: User, p: AgentProposal) -> None:
    """Every fact fetched again as the accepting person; refuses when any value changed, naming it.
    A fact counted from today is left out: its number changes every day by design."""
    if not p.facts:
        return
    from app.tools import ToolInputError, ToolRefused, call, delegated_run
    from app.tools.context import RunNotAllowed

    tools = {f["tool"] for f in p.facts.values()}
    try:
        with delegated_run(actor, p.agent, tools, check_stops=False) as ctx:
            changed = [name for name, f in sorted(p.facts.items()) if not f.get("counted")
                       and placeholders.extract(call(ctx, f["tool"], f["args"]), f["path"]) != f["value"]]
            if changed:
                _log_outside_app(actor, p, changed)
                raise Conflict(f"The data changed since this was proposed ({', '.join(changed)} changed): reject "
                               "it, and the agent will propose again with the new figures")
    except (ToolRefused, ToolInputError, PlaceholderError, NotFound, RunNotAllowed) as exc:
        raise Conflict(f"The data behind this proposal can't be checked again: {exc}") from None


def _log_outside_app(actor: User, p: AgentProposal, changed: list[str]) -> None:
    """A refused accept whose changed facts the app itself can't change (its agent's
    outside_app_facts, e.g. a deadline that moved): one run-log entry, fact_changed_outside_app."""
    from app.agents.core import runs
    from app.agents.core.agents import AGENTS
    agent = AGENTS.get(p.agent)
    outside = sorted(set(changed) & (agent.outside_app_facts if agent else frozenset()))
    if not outside:
        return
    run_id = f"accept-check-{uuid.uuid4().hex}"
    runs.start(p.company_id, run_id, p.agent, version=agent.version, trigger="accept_check", on_behalf_of_id=actor.id)
    runs.finish(p.company_id, run_id, RunStatus.DONE, steps=[{
        "step": 1, "tool": OUTSIDE_APP, "input": {"proposal_id": p.id, "changed": outside},
        "outcome": "refused", "error": f"{', '.join(outside)} changed with no change in the app behind it",
        "duration_ms": 0, "created_at": _now()}])


def accept(db: Session, actor: User, proposal_id: int, body: ProposalAcceptIn) -> AgentProposalOut:
    """Accept as written, or with the person's edit. Every check runs again first. Commits."""
    p = _get(db, proposal_id)
    if p.status != ProposalStatus.PROPOSED:
        raise Conflict(f"This proposal was already decided ({p.status})")
    now = _now()
    if _expired(p, now):
        _expire_due(db, now)
        db.commit()
        raise Conflict("This proposal expired before it was accepted")
    why = no_longer_true(db, p)
    if why:
        close_resolved(db, p, why)
        db.commit()
        raise Conflict(f"This is no longer true ({why}), so it was closed")
    subject = p.subject if body.subject is None else body.subject
    text = p.body if body.body is None else body.body
    edited = (subject, text) != (p.subject, p.body)
    if edited and (placeholders.names(subject) | placeholders.names(text)) - set(p.facts):
        raise InvalidInput("Your edit uses a placeholder this proposal has no value for")
    _refetch(actor, p)
    try:
        _recipients(db, p.party_id, list(p.recipient_contact_ids))
        _check_text(db, p, p.agent, subject, text, p.facts)
    except ProposalRefused as exc:
        raise Conflict(str(exc)) from None
    _carry_out(db, p, actor, actor.id, actor.company_id, subject=subject, body=text, edited=edited)
    return out(db, p)


def _carry_out(db: Session, p: AgentProposal, decider: User | str, decider_id: int | None, company_id: int, *,
               subject: str, body: str, edited: bool) -> None:
    """Move proposed → accepted/edited in one guarded update, then run the existing code. Commits."""
    now = _now()
    label = decider.email if isinstance(decider, User) else decider
    status = ProposalStatus.EDITED if edited else ProposalStatus.ACCEPTED
    won = db.execute(update(AgentProposal)
                     .where(AgentProposal.id == p.id, AgentProposal.status == ProposalStatus.PROPOSED)
                     .values(status=status, decided_at=now, decided_by_id=decider_id, decided_by_email=label,
                             edited_subject=subject if edited else "", edited_body=body if edited else "")
                     .execution_options(synchronize_session=False))
    if won.rowcount != 1:
        db.rollback()
        raise Conflict("This proposal was already decided")
    db.refresh(p)
    subject_out, body_out = placeholders.fill(subject, _values(p.facts)), placeholders.fill(body, _values(p.facts))
    action = AuditAction.AGENT_PROPOSAL_EDITED if edited else AuditAction.AGENT_PROPOSAL_ACCEPTED
    audit.record_policy(db, decider, action, f"Agent proposal #{p.id}", p.id, {
        "agent": p.agent, "action": p.action, "run_id": p.run_id, "target": f"{p.target_kind} {p.target_id}",
        **({"edited": {"subject": [p.subject, subject], "body": [p.body, body]}} if edited else {}),
    }, company_id=company_id)
    if p.action == ProposalAction.INTERNAL_FLAG:
        audit.record_policy(db, decider, AuditAction.AGENT_FLAG_RAISED, f"Agent proposal #{p.id}", p.id, {
            "agent": p.agent, "target": f"{p.target_kind} {p.target_id}", "text": body_out}, company_id=company_id)
        p.applied_at = now
        db.commit()
        return
    _recipients(db, p.party_id, list(p.recipient_contact_ids))
    client_emails.require_mail()
    daily_messages.queue_proposal(db, p, subject_out, body_out, now)  # sent at the client's daily send
    db.commit()


def reject(db: Session, actor: User, proposal_id: int, body: ProposalRejectIn) -> AgentProposalOut:
    reason = body.reason.strip()
    if not reason:
        raise InvalidInput("Say why it is rejected: the reason helps measure and improve the agent")
    p = _get(db, proposal_id)
    now = _now()
    won = db.execute(update(AgentProposal)
                     .where(AgentProposal.id == p.id, AgentProposal.status == ProposalStatus.PROPOSED)
                     .values(status=ProposalStatus.REJECTED, decided_at=now, decided_by_id=actor.id,
                             decided_by_email=actor.email, decision_reason=reason)
                     .execution_options(synchronize_session=False))
    if won.rowcount != 1:
        db.rollback()
        raise Conflict("This proposal was already decided")
    audit.record_policy(db, actor, AuditAction.AGENT_PROPOSAL_REJECTED, f"Agent proposal #{p.id}", p.id, {
        "agent": p.agent, "action": p.action, "run_id": p.run_id, "reason": reason})
    db.commit()
    db.refresh(p)
    return out(db, p)


# ------------------------------------------------------------------ reading
def list_proposals(db: Session, status: str | None = None, agent: str | None = None) -> list[AgentProposalOut]:
    """Newest first, optionally one status and/or one agent. Proposals past their expiry are recorded
    as expired first (as invoices are)."""
    if _expire_due(db, _now()):
        db.commit()
    q = select(AgentProposal).order_by(AgentProposal.proposed_at.desc(), AgentProposal.id.desc())
    if status:
        if status not in ProposalStatus.ALL:
            raise InvalidInput(f"Unknown status: {status}")
        q = q.where(AgentProposal.status == status)
    if agent:
        q = q.where(AgentProposal.agent == agent)
    return [out(db, p) for p in db.scalars(q).all()]


def detail(db: Session, proposal_id: int) -> AgentProposalOut:
    if _expire_due(db, _now()):
        db.commit()
    return out(db, _get(db, proposal_id))


def out(db: Session, p: AgentProposal) -> AgentProposalOut:
    edited = p.status == ProposalStatus.EDITED
    subject = p.edited_subject if edited else p.subject
    body = p.edited_body if edited else p.body
    values = _values(p.facts)
    try:
        subject, body = placeholders.fill(subject, values), placeholders.fill(body, values)
    except PlaceholderError:
        pass  # never stored that way; shown as written rather than failing the list
    ids = list(p.recipient_contact_ids)
    found = {c.id: c for c in db.scalars(select(PartyContact).where(PartyContact.id.in_(ids))).all()} if ids else {}
    return AgentProposalOut(
        id=p.id, run_id=p.run_id, agent=p.agent, action=p.action, message_type=p.message_type,
        target_kind=p.target_kind, target_id=p.target_id, party_id=p.party_id,
        recipients=[ProposalRecipientOut(contact_id=i, name=found[i].name if i in found else "",
                                         email=(found[i].email or "") if i in found else "") for i in ids],
        subject=subject, body=body, draft_subject=p.subject, draft_body=p.body,
        facts=[ProposalFactOut(name=n, tool=f["tool"], path=f["path"], format=f["format"], value=values[n][0],
                               shown_as=placeholders.render(*values[n])) for n, f in sorted(p.facts.items())],
        evidence=list(p.evidence), status=p.status, proposed_at=as_utc(p.proposed_at),
        expires_at=as_utc(p.expires_at) if p.expires_at else None, decided_at=as_utc(p.decided_at) if p.decided_at else None,
        decided_by_email=p.decided_by_email, decision_reason=p.decision_reason, edited=edited,
        applied_at=as_utc(p.applied_at) if p.applied_at else None, error=p.error, read_untrusted=p.read_untrusted,
        standard_wording=p.standard_wording, client_name=_client_name(db, p),
        sends_at=_sends_at(db, p))


def _client_name(db: Session, p: AgentProposal) -> str:
    """The client a proposal is about: its client, the client a flag is about (target "party"), or the
    client a PO is for (target "po"). "" when there is none."""
    party_id = p.party_id
    if party_id is None and p.target_kind == "party":
        party_id = p.target_id
    elif party_id is None and p.target_kind == "po":
        party_id = db.scalar(select(PurchaseOrder.party_id).where(PurchaseOrder.id == p.target_id))
    if party_id is None:
        return ""
    return db.scalar(select(Party.name).where(Party.id == party_id)) or ""


RUN_FAILED = "run_failed"  # a note kind, not an email kind
OUTSIDE_APP = "fact_changed_outside_app"
OUTSIDE_APP_NOTE_DAYS = 7  # no "seen" mark yet: the note stays for a week after the latest one


def notes(db: Session, agent: str) -> list[AgentNoteOut]:
    """What the inbox says above an agent's suggestions about today's runs (company time): flags not
    raised at the daily cap, flags raised with the fixed sentence when time ran short, and the latest
    run failing (e.g. the demo reset's run). Also, for the last 7 days: accepts refused because a fact
    the app can't change was changed (fact_changed_outside_app), to be looked into one by one."""
    from app.tenancy import company_of
    company_id = company_of(db)
    since = _day_start(db, company_id, company_today(db, company_id))
    today = list(db.scalars(select(AgentRun).where(AgentRun.agent == agent, AgentRun.started_at >= since)
                            .order_by(AgentRun.started_at, AgentRun.id)).all())
    out: list[AgentNoteOut] = []
    if today:
        steps = db.scalars(select(AgentRunStep).where(
            AgentRunStep.run_id.in_([r.run_id for r in today]),
            AgentRunStep.tool.in_(("cap_reached", "time_limit_reached"))).order_by(AgentRunStep.created_at)).all()
        for s in steps:
            count = int((s.input or {}).get("not_raised" if s.tool == "cap_reached" else "fixed_sentences") or 0)
            out.append(AgentNoteOut(kind=s.tool, count=count, at=as_utc(s.created_at)))
        last = today[-1]
        if last.status == RunStatus.FAILED:
            out.append(AgentNoteOut(kind=RUN_FAILED, at=as_utc(last.finished_at or last.started_at)))
    outside = db.scalars(select(AgentRunStep.created_at).join(AgentRun, AgentRun.run_id == AgentRunStep.run_id).where(
        AgentRun.agent == agent, AgentRunStep.tool == OUTSIDE_APP,
        AgentRunStep.created_at >= _now() - timedelta(days=OUTSIDE_APP_NOTE_DAYS))).all()
    if outside:
        out.append(AgentNoteOut(kind=OUTSIDE_APP, count=len(outside), at=max(as_utc(t) for t in outside)))
    return out


def _sends_at(db: Session, p: AgentProposal) -> datetime | None:
    """When an accepted client email waiting for the daily send goes out (P6-18)."""
    if p.action != ProposalAction.CLIENT_EMAIL or p.applied_at is not None:
        return None
    item = daily_messages.for_proposal(db, p.id)
    if item is None or item.status != "waiting":
        return None
    return daily_messages.out(db, item).sends_at

