"""The combined daily message per client contact (Phase 6 Step 5b, P6-18; owner's decisions of
2026-11-12).

What waits
    Every client email the app sends BY ITSELF: the Phase 3 approval reminders
    (services/approval_reminders.py) and accepted agent proposals (services/proposals.py). Each
    becomes one waiting item (models.WaitingMessage); never two for the same approval. Emails a
    person sends go out at once, are never combined or held back, and still count.

When it goes
    Once a day, at the company's send time (Admin › Reminders, default 9:00) in the CLIENT's time
    zone (the company's when the client has none). An item that arrives after today's send time
    waits until tomorrow. With "weekdays only" switched on, Saturday and Sunday are skipped
    (off by default: weekends are allowed on purpose).

One email per contact per day
    Every contact gets ONE email with all of their items that go out that day, addressed to them
    alone. One item: its own subject and text. Two or more: a combined email with a section each.
    A section whose item also went to someone else says so ("Also sent to: Dana Ruiz
    (escalation)"), in place of the CC an approval reminder used to have. An approval reminder's
    text and its ONE one-click link are made at sending, so the hours are current and the same
    link works for every contact. The company's internal BCC gets the item once (with its first
    To contact's email).

Checked again just before sending
    An item that no longer applies is dropped with the reason: the approval was confirmed or
    withdrawn meanwhile, the invoice was paid, its contacts were deactivated.

Limits (services/contact_limits.py)
    A combined email counts as ONE chasing email. A contact already chased today waits until
    tomorrow; one with 4 chasing emails this week (Monday to Sunday: on purpose, see
    contact_limits) waits until next Monday. An item waits while any of its To contacts is held; a
    held CC contact is left off that day. An approval reminder is counted toward its 3 only when it
    actually goes out.

Old items and revenue risk
    An agent's item that waited more than 7 days is dropped (its facts may be stale); approval
    reminders keep waiting. The company's admins get ONE email per item that has waited more than
    3 days, or that would go out after its deadline (an approval: the invoice submission window,
    period end + submission_window_days). The limit protects the client's inbox; it never stops
    the company's own team from hearing about a revenue risk.

Two workers, restarts
    Each item is claimed for the day (tried_on) with one guarded update before anything is sent,
    and an approval reminder is counted with its own guarded update: nothing goes out twice.
"""
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import clock as app_clock, email_kinds, mailer
from app.db import session_factory
from app.errors import Conflict, InvalidInput, NotFound
from app.models import (
    AgentProposal, AuditAction, Company, Invoice, MessageSource, MessageType, Party, PartyContact, User,
    WaitingMessage, WaitingStatus,
)
from app.policy.engine import submission_deadline
from app.policy.resolve import resolve_policy
from app.repositories.users import UserRepository
from app.schemas import WaitingMessageOut
from app.services import audit, client_approvals, client_emails, contact_limits, email_outbox, invoice_balance
from app.services.company_settings import sender_for
from app.tenancy import scope_to_company
from app.timeutil import as_utc

logger = logging.getLogger(__name__)

SENDER = "system (daily client email)"
AGENT_ITEM_DAYS = 7     # an agent's item older than this is dropped: its facts may be stale
ALERT_AFTER_DAYS = 3    # the admins hear about an item waiting longer than this
APPROVAL = client_approvals.RELATED


def _now() -> datetime:
    return app_clock.now()


# ---------------------------------------------------------------- queueing
def approval_key(approval_id: int) -> str:
    return f"approval:{approval_id}"


def is_waiting(db: Session, key: str) -> bool:
    return db.scalar(select(WaitingMessage.id).where(WaitingMessage.dedupe_key == key,
                                                     WaitingMessage.status == WaitingStatus.WAITING)) is not None


def queue_approval_reminder(db: Session, party_id: int, approval_id: int, now: datetime | None = None) -> bool:
    """The approval's next reminder waits for the daily send. False when one already waits (the
    database refuses a second). Commits."""
    db.add(WaitingMessage(party_id=party_id, source=MessageSource.AUTOMATIC, message_type=MessageType.APPROVAL_REQUEST,
                          related_kind=APPROVAL, related_id=approval_id, dedupe_key=approval_key(approval_id),
                          to_contact_ids=[], client_email_ids=[], created_at=now or _now()))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False
    return True


def queue_proposal(db: Session, p: AgentProposal, subject: str, body: str, now: datetime | None = None) -> WaitingMessage:
    """An accepted agent email waits for the daily send, with its accepted text. Staged: the caller commits."""
    item = WaitingMessage(party_id=p.party_id, source=MessageSource.AGENT, message_type=p.message_type,
                          related_kind=p.target_kind, related_id=p.target_id, proposal_id=p.id,
                          to_contact_ids=list(p.recipient_contact_ids), subject=subject, body=body,
                          client_email_ids=[], created_at=now or _now())
    db.add(item)
    db.flush()
    return item


# ---------------------------------------------------------------- when
@dataclass(frozen=True)
class Clock:
    """A client's send time: its zone, the hour, and whether weekends are skipped."""
    zone: ZoneInfo
    hour: int
    weekdays_only: bool

    def moment(self, day: date) -> datetime:
        return datetime.combine(day, time(self.hour), self.zone).astimezone(timezone.utc)

    def today(self, now: datetime) -> date:
        return now.astimezone(self.zone).date()


def clock(db: Session, company: Company, party_id: int) -> Clock:
    return Clock(contact_limits.client_zone(db, company.id, party_id), company.client_send_hour,
                 company.client_weekdays_only)


def next_send(item: WaitingMessage, c: Clock, now: datetime) -> datetime:
    """When the item can next go out: today's send time if it is still to come (or due now), else
    the next day's; never before held_until, never twice on one day, weekends skipped when asked."""
    day = c.today(now)
    if item.held_until is not None and item.held_until > day:
        day = item.held_until
    created = as_utc(item.created_at)
    for _ in range(21):
        moment = c.moment(day)
        if (not (c.weekdays_only and day.weekday() >= 5)
                and not (item.tried_on is not None and day <= item.tried_on)
                and created <= moment):
            return moment
        day += timedelta(days=1)
    return c.moment(day)


# ---------------------------------------------------------------- the daily send
def send_due(now: datetime | None = None) -> int:
    """Run by the mail worker every minute: tell the admins about items at risk, drop old agent
    items, and send every item whose send time has come. Returns how many emails went out."""
    if not mailer.is_configured():
        return 0
    now = now or _now()
    with session_factory()() as db:  # a system session: every company's waiting items
        companies = sorted(set(db.scalars(select(WaitingMessage.company_id).where(
            WaitingMessage.status == WaitingStatus.WAITING))))
    sent = 0
    for company_id in companies:
        try:
            sent += _company(company_id, now)
        except Exception:  # one company never stops the others
            logger.exception("Daily client email for company %s failed", company_id)
    return sent


def _company(company_id: int, now: datetime) -> int:
    with session_factory()() as db:
        scope_to_company(db, company_id)
        company = db.get(Company, company_id)
        if company is None:
            return 0
        _drop_old_agent_items(db, now)
        items = list(db.scalars(select(WaitingMessage).where(WaitingMessage.status == WaitingStatus.WAITING)
                                .order_by(WaitingMessage.id)))
        sent = 0
        for party_id in sorted({i.party_id for i in items}):
            c = clock(db, company, party_id)
            due = [i.id for i in items if i.party_id == party_id and next_send(i, c, now) <= now]
            if not due:
                continue
            claimed = _claim(db, due, c.today(now))
            if claimed:
                sent += _send_party(db, company, party_id, claimed, c.today(now), now)
        _alert(db, company, now)  # after sending: only what still waits
        return sent


def _claim(db: Session, ids: list[int], today: date) -> list[WaitingMessage]:
    """Mark the items as looked at today, in one guarded update: a second worker gets none of them."""
    got = db.execute(update(WaitingMessage).where(
        WaitingMessage.id.in_(ids), WaitingMessage.status == WaitingStatus.WAITING,
        or_(WaitingMessage.tried_on.is_(None), WaitingMessage.tried_on < today))
        .values(tried_on=today).returning(WaitingMessage.id).execution_options(synchronize_session=False))
    claimed = [r[0] for r in got]
    db.commit()
    return list(db.scalars(select(WaitingMessage).where(WaitingMessage.id.in_(claimed)).order_by(WaitingMessage.id)))


@dataclass
class _Ready:
    """An item that goes out today, with what goes in it."""
    item: WaitingMessage
    to: list[str]
    cc: list[str]
    bcc: list[str]
    category: str
    subject: str = ""
    body: str = ""
    approval: object | None = None   # the approval context, for a reminder
    link_hash: str = ""
    email_ids: list[int] = field(default_factory=list)


def _close(item: WaitingMessage, status: str, reason: str, now: datetime, by: str = SENDER) -> None:
    item.status, item.reason, item.closed_at, item.closed_by_email = status, reason, now, by
    item.held_until = None


def _drop(db: Session, item: WaitingMessage, reason: str, now: datetime) -> None:
    _close(item, WaitingStatus.DROPPED, reason, now)
    if item.proposal_id is not None:
        p = db.get(AgentProposal, item.proposal_id)
        if p is not None:
            p.error = f"Not sent: {reason}"
    db.commit()
    logger.info("Waiting client email %s dropped: %s", item.id, reason)


def _contacts(db: Session, party_id: int, ids: list[int]) -> list[PartyContact]:
    if not ids:
        return []
    rows = db.scalars(select(PartyContact).where(PartyContact.party_id == party_id, PartyContact.id.in_(ids))).all()
    return [c for c in sorted(rows, key=lambda c: ids.index(c.id)) if c.active and c.email]


def _still_needed(db: Session, item: WaitingMessage, today: date) -> str:
    """Why an agent's item no longer applies; "" when it still does."""
    if item.related_kind == APPROVAL and item.related_id is not None:
        try:
            a = client_approvals.reminder_context(db, item.related_id).approval
        except NotFound:
            return "The approval no longer exists"
        return "" if a.status in client_approvals.OPEN_STATUSES else f"The approval is {a.status} now"
    if item.message_type == MessageType.PAYMENT_REMINDER and item.related_kind == "invoice" and item.related_id:
        invoice = db.get(Invoice, item.related_id)
        if invoice is None:
            return "The invoice no longer exists"
        return invoice_balance.reminder_block(db, invoice, today)
    return ""


def _prepare(db: Session, item: WaitingMessage, today: date, now: datetime) -> _Ready | None:
    """What the item sends today, or None when it was dropped."""
    if item.related_kind == APPROVAL and item.source == MessageSource.AUTOMATIC:
        try:
            ctx = client_approvals.reminder_context(db, item.related_id)
        except NotFound:
            _drop(db, item, "The approval no longer exists", now)
            return None
        why = client_approvals.reminder_still_needed(ctx)
        if why:
            _drop(db, item, why, now)
            return None
        try:
            to, cc, bcc = client_approvals.reminder_recipients(db, ctx, today)
        except InvalidInput as exc:
            _drop(db, item, exc.message, now)
            return None
        return _Ready(item, to, cc, bcc, email_kinds.CHASING, approval=ctx)
    found = _contacts(db, item.party_id, list(item.to_contact_ids))
    if not found:
        _drop(db, item, "None of its contacts is active any more", now)
        return None
    why = _still_needed(db, item, today)
    if why:
        _drop(db, item, why, now)
        return None
    category = email_kinds.CLIENT_MESSAGE_CATEGORY.get(item.message_type, email_kinds.CHASING)
    return _Ready(item, [c.email for c in found], [], [], category, item.subject, item.body)


def _send_party(db: Session, company: Company, party_id: int, items: list[WaitingMessage], today: date,
                now: datetime) -> int:
    ready = [r for r in (_prepare(db, i, today, now) for i in items) if r is not None]
    if not ready:
        return 0
    # Who is at the limit: by contact id; an address that isn't a saved contact is never counted.
    addresses = {a for r in ready for a in (*r.to, *r.cc)}
    contact_of = {c.email.lower(): c for c in contact_limits.contacts_for(db, party_id, addresses)}
    held = contact_limits.hold(db, company.id, [c.id for c in contact_of.values()], today, now)

    def holding(address: str) -> tuple[str, date] | None:
        c = contact_of.get(address.lower())
        return held.get(c.id) if c is not None else None

    going: list[_Ready] = []
    for r in ready:
        if r.category == email_kinds.CHASING:
            blocked = [h for a in r.to if (h := holding(a)) is not None]
            if blocked:
                r.item.reason = "; ".join(sorted({why for why, _ in blocked}))
                r.item.held_until = max(until for _, until in blocked)
                db.commit()
                continue
            r.cc = [a for a in r.cc if holding(a) is None]
        if r.approval is not None:
            started = client_approvals.start_reminder(db, r.approval, now)
            if started is None:
                _drop(db, r.item, "Another process already sent this reminder", now)
                continue
            r.subject, r.body, r.link_hash = started
        going.append(r)
    if not going:
        return 0

    # One email per address, with every item that goes to it today.
    by_address: dict[str, list[tuple[_Ready, bool]]] = {}
    for r in going:
        for a in r.to:
            by_address.setdefault(a.lower(), []).append((r, False))
        for a in r.cc:
            if a.lower() not in {x.lower() for x in r.to}:
                by_address.setdefault(a.lower(), []).append((r, True))
    sent = 0
    for address, parts in by_address.items():
        try:
            email_id = _send_one(db, company, party_id, address, parts, contact_of, now)
        except (Conflict, InvalidInput) as exc:
            logger.warning("Daily client email to %s not sent: %s", address, exc)
            continue
        for r, _ in parts:
            r.email_ids.append(email_id)
        sent += 1
    for r in going:
        _finish(db, r, today, now)
    return sent


def _label(address: str, contact_of: dict[str, PartyContact], escalation: bool) -> str:
    c = contact_of.get(address.lower())
    name = c.name if c is not None and c.name else address
    return f"{name} (escalation)" if escalation else name


def _others(r: _Ready, address: str, contact_of: dict[str, PartyContact]) -> str:
    """'Also sent to: ...' for an item that went to more than this address."""
    names = [_label(a, contact_of, False) for a in r.to if a.lower() != address]
    names += [_label(a, contact_of, True) for a in r.cc if a.lower() != address]
    return f"Also sent to: {', '.join(names)}" if names else ""


def signed(text: str, company: Company) -> str:
    """Every email the daily send sends ends with the company's name (its sender name, else its
    display name), one item or several. So an agent's draft never signs itself (no "[Your Name]")."""
    return f"{text.rstrip()}\n\n{sender_for(company)}"


def _send_one(db: Session, company: Company, party_id: int, address: str, parts: list[tuple[_Ready, bool]],
              contact_of: dict[str, PartyContact], now: datetime) -> int:
    bcc: list[str] = []
    for r, _ in parts:  # the company's own copy: once per item, with its first To address
        if r.bcc and r.to and r.to[0].lower() == address:
            bcc += [b for b in r.bcc if b not in bcc]
    source = MessageSource.AGENT if any(r.item.source == MessageSource.AGENT for r, _ in parts) else MessageSource.AUTOMATIC
    category = (email_kinds.CHASING if any(r.category == email_kinds.CHASING for r, _ in parts)
                else email_kinds.TRANSACTIONAL)
    if len(parts) == 1:
        r = parts[0][0]
        also = _others(r, address, contact_of)
        body = signed(f"{r.body}\n\n{also}" if also else r.body, company)
        email = client_emails.send_now(db, SENDER, party_id, r.item.message_type, [address], [], bcc, r.subject, body,
                                       r.item.related_kind, r.item.related_id, source=source,
                                       proposal_id=r.item.proposal_id, category=category, at=now)
        return email.id
    who = sender_for(company)
    subject = f"{len(parts)} messages from {who}"
    lines = ["Hello,", "", f"Here are today's {len(parts)} messages from {who}, together in one email.", ""]
    for n, (r, _) in enumerate(parts, start=1):
        lines += [f"{n}. {r.subject}", "-" * 60, r.body.strip()]
        also = _others(r, address, contact_of)
        if also:
            lines += ["", also]
        lines.append("")
    email = client_emails.send_now(db, SENDER, party_id, MessageType.COMBINED, [address], [], bcc, subject,
                                   signed("\n".join(lines), company), source=source, category=category, at=now)
    return email.id


def _finish(db: Session, r: _Ready, today: date, now: datetime) -> None:
    item = r.item
    if not r.email_ids:  # nothing went out (mail refused): try again at the next send
        item.reason = "The email could not be sent; it is tried again at the next send time"
        db.commit()
        return
    _close(item, WaitingStatus.SENT, "", now)
    item.client_email_ids = list(r.email_ids)
    if r.approval is not None:
        client_approvals.finish_reminder(db, r.approval, r.link_hash, r.email_ids[0], today, now)
    if item.proposal_id is not None:
        p = db.get(AgentProposal, item.proposal_id)
        if p is not None:
            from app.repositories.client_emails import ClientEmailRepository
            first = ClientEmailRepository(db).get(r.email_ids[0])
            p.client_email_id, p.outbox_id, p.applied_at = r.email_ids[0], first.outbox_id if first else None, now
    db.commit()


# ---------------------------------------------------------------- old items, admins told
def _drop_old_agent_items(db: Session, now: datetime) -> None:
    old = db.scalars(select(WaitingMessage).where(
        WaitingMessage.status == WaitingStatus.WAITING, WaitingMessage.source == MessageSource.AGENT,
        WaitingMessage.created_at < now - timedelta(days=AGENT_ITEM_DAYS))).all()
    for item in old:
        _drop(db, item, f"It waited more than {AGENT_ITEM_DAYS} days, so its facts may be out of date", now)


def deadline(db: Session, item: WaitingMessage) -> date | None:
    """The deadline the item is about: for an approval, the last day to submit that period's invoice."""
    if item.related_kind != APPROVAL or item.related_id is None:
        return None
    from app.services.invoice_build import billing_period
    try:
        ctx = client_approvals.reminder_context(db, item.related_id)
    except NotFound:
        return None
    period = billing_period(db, ctx.party.id, ctx.approval.end_date)
    return submission_deadline(period.end, resolve_policy(db, party_id=ctx.party.id, as_of=period.end))


def _alert(db: Session, company: Company, now: datetime) -> None:
    """One email to the company's admins per item at risk: waiting over 3 days, or going out after its deadline."""
    items = db.scalars(select(WaitingMessage).where(WaitingMessage.status == WaitingStatus.WAITING,
                                                    WaitingMessage.alerted_at.is_(None))).all()
    for item in items:
        c = clock(db, company, item.party_id)
        goes = next_send(item, c, now)
        waited = (now - as_utc(item.created_at)).days
        due = deadline(db, item)
        late = due is not None and goes.astimezone(c.zone).date() > due
        if waited <= ALERT_AFTER_DAYS and not late:
            continue
        party = db.get(Party, item.party_id)
        what = _describe(db, item)
        why = (f"It would go out on {goes.astimezone(c.zone):%a %b %d}, after its deadline of {due:%a %b %d}."
               if late else f"It has waited {waited} days.")
        lines = [f"A client email for {party.name if party else 'a client'} is still waiting to be sent:", "",
                 f"  {what}", f"  {why}", f"  Why it waits: {item.reason or 'the next daily send time has not come yet'}", "",
                 "The limit on chasing emails protects the client's inbox. Check whether someone should "
                 "contact the client directly, or cancel the email on the client's page.",
                 f"\n{client_emails_link(item.party_id)}"]
        admins = [a.email for a in UserRepository(db).list_admins(company.id) if a.is_active]
        email_outbox.queue_and_send(admins, f"Client email waiting: {what}", "\n".join(lines).strip(), "admin_alert",
                                    company_id=company.id)
        item.alerted_at = now
        db.commit()


def client_emails_link(party_id: int) -> str:
    from app.services.notifications import _link
    link = _link(f"/admin/clients/{party_id}")
    return f"Open the client: {link}" if link else ""


# ---------------------------------------------------------------- the client page
def _describe(db: Session, item: WaitingMessage) -> str:
    if item.related_kind == APPROVAL and item.source == MessageSource.AUTOMATIC and item.related_id is not None:
        try:
            ctx = client_approvals.reminder_context(db, item.related_id)
        except NotFound:
            return "Approval reminder"
        a = ctx.approval
        who = ctx.user.full_name or ctx.user.email
        return f"Approval reminder: {who}, {a.start_date:%b %d} to {a.end_date:%b %d}"
    return item.subject or "Agent email"


def _recipient_names(db: Session, item: WaitingMessage, today: date) -> list[str]:
    if item.source == MessageSource.AGENT:
        return [c.name or (c.email or "") for c in _contacts(db, item.party_id, list(item.to_contact_ids))]
    try:
        ctx = client_approvals.reminder_context(db, item.related_id)
        to, cc, _ = client_approvals.reminder_recipients(db, ctx, today)
    except (NotFound, InvalidInput):
        return []
    contact_of = {c.email.lower(): c for c in contact_limits.contacts_for(db, item.party_id, [*to, *cc])}
    return [_label(a, contact_of, False) for a in to] + [_label(a, contact_of, True) for a in cc]


def out(db: Session, item: WaitingMessage, now: datetime | None = None) -> WaitingMessageOut:
    now = now or _now()
    company = db.get(Company, item.company_id)
    c = clock(db, company, item.party_id)
    goes = next_send(item, c, now) if item.status == WaitingStatus.WAITING else None
    return WaitingMessageOut(
        id=item.id, party_id=item.party_id, source=item.source, message_type=item.message_type,
        description=_describe(db, item), recipients=_recipient_names(db, item, c.today(now)), status=item.status,
        reason=item.reason, created_at=as_utc(item.created_at), sends_at=max(goes, now) if goes else None,
        proposal_id=item.proposal_id, closed_at=as_utc(item.closed_at) if item.closed_at else None,
        closed_by_email=item.closed_by_email)


def list_for_party(db: Session, party_id: int) -> list[WaitingMessageOut]:
    if db.get(Party, party_id) is None:
        raise NotFound("Client not found")
    rows = db.scalars(select(WaitingMessage).where(WaitingMessage.party_id == party_id,
                                                   WaitingMessage.status == WaitingStatus.WAITING)
                      .order_by(WaitingMessage.id)).all()
    return [out(db, r) for r in rows]


def for_proposal(db: Session, proposal_id: int) -> WaitingMessage | None:
    return db.scalar(select(WaitingMessage).where(WaitingMessage.proposal_id == proposal_id)
                     .order_by(WaitingMessage.id.desc()).limit(1))


def cancel(db: Session, actor: User, item_id: int) -> WaitingMessageOut:
    """An admin cancels a waiting item. A cancelled approval reminder skips that one only: the next
    one comes due approval_reminder_every_days later. Audited."""
    item = db.get(WaitingMessage, item_id)
    if item is None:
        raise NotFound("Waiting email not found")
    what = _describe(db, item)
    now = _now()
    won = db.execute(update(WaitingMessage).where(WaitingMessage.id == item.id,
                                                  WaitingMessage.status == WaitingStatus.WAITING)
                     .values(status=WaitingStatus.CANCELLED, closed_at=now, closed_by_email=actor.email,
                             reason=f"Cancelled by {actor.email}", held_until=None)
                     .execution_options(synchronize_session=False))
    if won.rowcount != 1:
        db.rollback()
        raise Conflict("This email is no longer waiting: it was sent, dropped or cancelled")
    if item.proposal_id is not None:
        p = db.get(AgentProposal, item.proposal_id)
        if p is not None:
            p.error = f"Not sent: cancelled by {actor.email}"
    party = db.get(Party, item.party_id)
    audit.record_policy(db, actor, AuditAction.WAITING_MESSAGE_CANCELLED, f"Client: {party.name if party else ''}",
                        item.id, {"email": what})
    db.commit()
    db.refresh(item)
    return out(db, item)
