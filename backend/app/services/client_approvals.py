"""Client approvals (Phase 3 Step 5): the client confirms an assignment's internally approved hours
over a date range (a Sunday→Saturday week by default).

* Request: an admin sends it (no draft) to the client's default approval recipients, with the
  default CC and the internal BCC; email and signed-timesheet requests carry a one-click link.
  Portal clients (e.g. Beeline) get no email: the admin records what the portal shows. The hours
  shown are snapshotted per day.
* Reminders go out automatically (services/approval_reminders.py): every
  approval_reminder_every_days, at most MAX_REMINDERS. A due reminder waits for the client's daily
  send (services/daily_messages.py, P6-18), which makes its text and ONE new link (cancelling the
  old one) shared by every contact it goes to. The first goes To only; once escalation_after_days
  have passed since it, the escalation contact gets it too (contacts.reminder_recipients).
* Received: an admin enters what the client approved (any channel) and who approved it, with
  evidence files; or the approver uses the one-click link.
* Confirmed only when nothing stands in the way (`problems`): the client's figures equal the hours
  internally approved now, those equal what the client was shown, the approver is a contact marked
  "can approve", and no PO with overrun_behavior = block would go beyond its cap. Confirmed hours
  are what POs and invoices count (services/billing_hours.py). Through the link, a clean approval
  is confirmed at once.
* Disputed (the client asked for changes, or an admin marks it) and withdrawn (set aside, e.g. while
  the timesheet is fixed) records free nothing on their own; a withdrawn one lets a new request
  cover its dates. Ranges of one assignment never overlap otherwise.
Confirmations, disputes and withdrawals are audited. Internal approval for pay is never affected.
"""
import hashlib
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app import images, storage
from app.errors import Conflict, InvalidInput, NotFound
from app.models import (
    ApprovalChannel, ApprovalLink, ApprovalStatus, Assignment, AuditAction, ClientApproval, ClientApprovalDay,
    ClientApprovalEvidence, ClientEmailAction, ClientEmailActionKind, MessageSource, MessageType, Party, PartyContact, User,
)
from app.money import week_end_saturday, week_start_sunday
from app.policy.resolve import resolve_policy
from app.repositories.client_approvals import ClientApprovalRepository
from app.repositories.client_emails import ClientEmailRepository
from app.repositories.companies import CompanyRepository
from app.repositories.contacts import ContactRepository
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.purchase_orders import PurchaseOrderRepository
from app.schemas import (
    ApprovalDayOut, ApprovalEvidenceOut, ApprovalToRequestOut, ClientApprovalOut, ClientApprovalReceivedIn,
    ClientApprovalRequestIn, PublicApprovalIn, PublicApprovalOut, PublicChangesIn,
)
from app.services import audit, client_emails, contacts, purchase_orders
from app.services.billing_hours import Piece, approved_pieces, regular_and_overtime
from app.services.company_settings import sender_for
from app.services.notifications import _day, _hours, _link
from app.services.policies import company_today
from app.tenancy import scope_to_company, unscoped
from app.timeutil import as_utc

MAX_REMINDERS = 3
OPEN_STATUSES = (ApprovalStatus.REQUESTED, ApprovalStatus.REMINDED)  # still waiting for the client
LINK_DAYS = 14
OPEN_WEEKS = 13  # weeks to request are looked for this far back
RELATED = "client_approval"
LINK_ACTOR = "approver via one-click link"


@dataclass
class _Ctx:
    """An approval with its assignment, person and client."""
    approval: ClientApproval
    assignment: Assignment
    user: User
    party: Party


def _assignment(db: Session, assignment_id: int) -> tuple[Assignment, User, Party]:
    found = next((row for row in AssignmentRepository(db).list_with_names() if row[0].id == assignment_id), None)
    if found is None:
        raise NotFound("Assignment not found")
    return found


def _ctx(db: Session, approval_id: int) -> _Ctx:
    approval = ClientApprovalRepository(db).get(approval_id)
    if approval is None:
        raise NotFound("Client approval not found")
    return _Ctx(approval, *_assignment(db, approval.assignment_id))


def _who(user: User) -> str:
    return user.full_name or user.email


def _label(c: _Ctx) -> str:
    return f"Client approval: {_who(c.user)} at {c.party.name}"


def _internal(db: Session, assignment_id: int, first: date, last: date) -> list[Piece]:
    return approved_pieces(db, [assignment_id], first, last, basis="internal")


def day_rows(pieces: list[Piece]) -> list[ApprovalDayOut]:
    """Regular and overtime minutes per day."""
    by_day: dict[date, list[int]] = {}
    for p in pieces:
        day = by_day.setdefault(p.work_date, [0, 0])
        day[1 if p.kind == "overtime" else 0] += p.minutes
    return [ApprovalDayOut(work_date=d, regular_minutes=r, overtime_minutes=o) for d, (r, o) in sorted(by_day.items())]


def _hours_text(regular: int, overtime: int) -> str:
    return f"{_hours(regular)} regular" + (f" + {_hours(overtime)} overtime" if overtime else "")


def _can_approve(db: Session, party_id: int, email: str) -> PartyContact | None:
    found = ContactRepository(db).find_by_email(party_id, email) if email else None
    return found if found is not None and found.active and found.can_approve else None


# ---------------------------------------------------------------- what stands in the way
def _po_block(db: Session, c: _Ctx) -> list[str]:
    """POs with overrun_behavior = block that confirming these hours would take beyond their cap."""
    today = company_today(db, c.approval.company_id)
    repo = PurchaseOrderRepository(db)
    out = []
    for po_id in repo.pos_of_assignments([c.assignment.id])[c.assignment.id]:
        po = repo.get(po_id)
        if po is None or purchase_orders.overrun_behavior(db, po.party_id, today) != purchase_orders.BLOCK:
            continue
        version = repo.versions([po.id])[po.id][-1]
        used = purchase_orders.usage(db, po, version, repo.assignment_ids([po.id])[po.id],
                                     also_confirmed=(c.approval.id,))
        over = sum(t.over_minutes for (day, a), t in used.over_days.items()
                   if a == c.assignment.id and c.approval.start_date <= day <= c.approval.end_date)
        if over:
            out.append(f"Confirming would take PO {po.number} {_hours(over)} beyond its cap, and the client's "
                       "policy blocks that: amend the PO first")
    return out


def problems(db: Session, c: _Ctx, current: tuple[int, int] | None = None) -> list[str]:
    """Why the approval can't be confirmed (or, once confirmed, no longer counts)."""
    a = c.approval
    if a.status == ApprovalStatus.WITHDRAWN:
        return []
    if current is None:
        current = regular_and_overtime(_internal(db, a.assignment_id, a.start_date, a.end_date))
    shown = (a.internal_regular_minutes, a.internal_overtime_minutes)
    client = (a.client_regular_minutes, a.client_overtime_minutes)
    out: list[str] = []
    if a.status == ApprovalStatus.CONFIRMED:
        if client != current:
            out.append(f"Hours approved internally changed after the client confirmed them ({_hours_text(*current)} "
                       "now): this approval no longer counts. Withdraw it and request again")
        return out
    if current != shown:
        out.append(f"Hours approved internally changed since the request ({_hours_text(*shown)} then, "
                   f"{_hours_text(*current)} now): withdraw it and request again")
    if a.client_regular_minutes is None:
        out.append("The client hasn't answered yet")
        return out
    if client != current:
        out.append(f"The client approved {_hours_text(*client)}; {_hours_text(*current)} are approved internally. "
                   "Fix the timesheet, or mark this disputed")
    if a.approver_contact_id is None and _can_approve(db, c.party.id, a.approver_email) is None:
        out.append(f"{a.approver_name or a.approver_email or 'The approver'} isn't a contact marked \"can approve\" "
                   f"for {c.party.name}")
    if not out:
        out += _po_block(db, c)
    return out


def _out(db: Session, c: _Ctx) -> ClientApprovalOut:
    a = c.approval
    current = regular_and_overtime(_internal(db, a.assignment_id, a.start_date, a.end_date))
    repo = ClientApprovalRepository(db)
    return ClientApprovalOut(
        id=a.id, assignment_id=a.assignment_id, user_name=_who(c.user), party_id=c.party.id, party_name=c.party.name,
        start_date=a.start_date, end_date=a.end_date, channel=a.channel, status=a.status,
        internal_regular_minutes=a.internal_regular_minutes, internal_overtime_minutes=a.internal_overtime_minutes,
        current_regular_minutes=current[0], current_overtime_minutes=current[1],
        client_regular_minutes=a.client_regular_minutes, client_overtime_minutes=a.client_overtime_minutes,
        approver_name=a.approver_name, approver_email=a.approver_email, note=a.note, reminders_sent=a.reminders_sent,
        requested_by_email=a.requested_by_email, requested_at=as_utc(a.requested_at),
        received_at=as_utc(a.received_at) if a.received_at else None,
        confirmed_at=as_utc(a.confirmed_at) if a.confirmed_at else None, confirmed_by_email=a.confirmed_by_email,
        problems=problems(db, c, current),
        days=[ApprovalDayOut(work_date=d.work_date, regular_minutes=d.regular_minutes,
                             overtime_minutes=d.overtime_minutes) for d in repo.days(a.id)],
        evidence=[ApprovalEvidenceOut(id=e.id, filename=e.filename, mime_type=e.mime_type,
                                      uploaded_by_email=e.uploaded_by_email, created_at=as_utc(e.created_at))
                  for e in repo.evidence(a.id)],
    )


def list_approvals(db: Session, statuses: tuple[str, ...] = ApprovalStatus.ALL) -> list[ClientApprovalOut]:
    rows = {a.id: (a, u, p) for a, u, p in AssignmentRepository(db).list_with_names()}
    return [_out(db, _Ctx(x, *rows[x.assignment_id])) for x in ClientApprovalRepository(db).by_status(statuses)
            if x.assignment_id in rows]


def get_approval(db: Session, approval_id: int) -> ClientApprovalOut:
    return _out(db, _ctx(db, approval_id))


def _channel(policy_value: object) -> str:
    return str(policy_value) if policy_value in ApprovalChannel.ALL else ApprovalChannel.EMAIL


def weeks_to_request(db: Session, actor: User) -> list[ApprovalToRequestOut]:
    """Weeks (clipped to each assignment's dates) with internally approved hours, on clients that
    require approval, that no approval covers yet. Oldest first, back OPEN_WEEKS weeks."""
    today = company_today(db, actor.company_id)
    first_week = week_start_sunday(today) - timedelta(weeks=OPEN_WEEKS)
    repo = ClientApprovalRepository(db)
    out: list[ApprovalToRequestOut] = []
    for assignment, user, party in AssignmentRepository(db).list_with_names():
        start = max(assignment.start_date, first_week)
        end = min(assignment.end_date or today, today)
        if end < start:
            continue
        pieces = _internal(db, assignment.id, start, end)
        week = week_start_sunday(start)
        while week <= end:
            first, last = max(week, assignment.start_date), min(week_end_saturday(week), end)
            inside = [p for p in pieces if first <= p.work_date <= last]
            policy = resolve_policy(db, assignment_id=assignment.id, as_of=week)
            if inside and policy.get("require_client_approval") and not repo.overlapping(assignment.id, first, last):
                regular, overtime = regular_and_overtime(inside)
                out.append(ApprovalToRequestOut(
                    assignment_id=assignment.id, user_name=_who(user), party_name=party.name, start_date=first,
                    end_date=last, regular_minutes=regular, overtime_minutes=overtime,
                    channel=_channel(policy.get("approval_channel"))))
            week += timedelta(days=7)
    return sorted(out, key=lambda w: (w.start_date, w.party_name, w.user_name))


# ---------------------------------------------------------------- emails and links
def _new_link(db: Session, approval: ClientApproval, now: datetime) -> str:
    """A fresh link token (cancelling older unused links). Only its hash is stored."""
    repo = ClientApprovalRepository(db)
    repo.cancel_links(approval.id, now)
    token = secrets.token_urlsafe(32)
    repo.stage(ApprovalLink(client_approval_id=approval.id, token_hash=_hash(token),
                            expires_at=now + timedelta(days=LINK_DAYS)))
    return token


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _recipients(db: Session, c: _Ctx) -> tuple[list[str], list[str], list[str]]:
    """Default To/CC/BCC for approval requests; with no defaults, the client's approvers."""
    to, cc, bcc = contacts.default_addresses(db, c.party.id, MessageType.APPROVAL_REQUEST)
    if not to:
        to = [x.email for x in ContactRepository(db).for_party(c.party.id) if x.active and x.can_approve and x.email]
    if not to:
        raise InvalidInput(f"{c.party.name} has no approval recipients: add a contact marked \"can approve\", "
                           "or set the default recipients for approval requests")
    return to, cc, bcc


def _body(db: Session, c: _Ctx, url: str, reminder: int) -> tuple[str, str]:
    a = c.approval
    company = CompanyRepository(db).get(a.company_id)
    who, period = _who(c.user), f"{_day(a.start_date)} to {_day(a.end_date)}"
    subject = (f"Reminder: please approve {who}'s hours, {period}" if reminder
               else f"Please approve {who}'s hours, {period}")
    lines = ["Hello,", "",
             f"{sender_for(company) if company else 'We'} asks you to approve the hours {who} worked for {c.party.name} "
             f"from {period}:", ""]
    lines += [f"  {_day(d.work_date)}: {_hours(d.regular_minutes + d.overtime_minutes)}"
              for d in ClientApprovalRepository(db).days(a.id)]
    lines += ["", f"Total: {_hours_text(a.internal_regular_minutes, a.internal_overtime_minutes)}", ""]
    if url:
        lines += [f"Approve or request changes here (single use, valid for {LINK_DAYS} days):", url, ""]
    if a.channel == ApprovalChannel.SIGNED_TIMESHEET:
        lines.append("Or reply to this email with the signed timesheet attached.")
    elif not url:
        lines.append("Please reply to this email to approve, or to say what needs changing.")
    lines += ["", "Thank you."]
    return subject, "\n".join(lines)


# ---------------------------------------------------------------- reminders, at the daily send (P6-18)
def reminder_context(db: Session, approval_id: int) -> _Ctx:
    return _ctx(db, approval_id)


def reminder_still_needed(c: _Ctx) -> str:
    """Why a waiting reminder is no longer needed; "" when it still is."""
    a = c.approval
    if a.status not in (ApprovalStatus.REQUESTED, ApprovalStatus.REMINDED):
        return f"The approval is {a.status} now"
    if a.channel == ApprovalChannel.PORTAL:
        return "The approval moved to the client's portal"
    if a.reminders_sent >= MAX_REMINDERS:
        return f"All {MAX_REMINDERS} reminders were already sent"
    return ""


def reminder_recipients(db: Session, c: _Ctx, today: date) -> tuple[list[str], list[str], list[str]]:
    """(To, CC, BCC) of the next reminder: To only at first, the escalation contacts once
    escalation_after_days have passed since the first reminder."""
    to, cc, bcc = _recipients(db, c)
    policy = resolve_policy(db, party_id=c.party.id, as_of=today)
    escalation = [x.email for x in ContactRepository(db).for_party(c.party.id)
                  if x.active and x.is_escalation and x.email]
    to, cc = contacts.reminder_recipients(to, escalation, c.approval.first_reminder_on, today,
                                          int(policy.get("escalation_after_days")))
    return to, cc, bcc


def start_reminder(db: Session, c: _Ctx, now: datetime) -> tuple[str, str, str] | None:
    """Count the next reminder (once, even with two workers: commits) and make its ONE link.
    Returns (subject, body, link hash), or None when another process already sent it."""
    a = c.approval
    n = a.reminders_sent
    if not ClientApprovalRepository(db).claim_reminder(a.id, n, now):
        return None
    db.refresh(a)
    token = _new_link(db, a, now)
    subject, body = _body(db, c, _link(f"/approve/{token}"), n + 1)
    return subject, body, _hash(token)


def finish_reminder(db: Session, c: _Ctx, link_hash: str, email_id: int | None, today: date, now: datetime) -> None:
    """After the daily send: tie the link to the first email that carried it. Commits."""
    a = c.approval
    link = ClientApprovalRepository(db).link_by_hash(link_hash)
    if link is not None:
        link.client_email_id = email_id
    a.last_sent_at = now
    if a.first_reminder_on is None:
        a.first_reminder_on = today
    ClientApprovalRepository(db).save()


def send_email(db: Session, c: _Ctx, sender: str, now: datetime | None = None) -> None:
    """The request, sent at once because an admin pressed Send (a person's email: never held back).
    Reminders go through the client's daily send (start_reminder / finish_reminder). Commits."""
    a = c.approval
    now = now or datetime.now(timezone.utc)
    to, cc, bcc = _recipients(db, c)
    token = _new_link(db, a, now)
    subject, body = _body(db, c, _link(f"/approve/{token}"), 0)
    email = client_emails.send_now(db, sender, c.party.id, MessageType.APPROVAL_REQUEST, to, cc, bcc, subject, body,
                                   RELATED, a.id, source=MessageSource.PERSON)
    link = ClientApprovalRepository(db).link_by_hash(_hash(token))
    if link is not None:
        link.client_email_id = email.id
    a.last_sent_at = now
    ClientApprovalRepository(db).save()


def _action(db: Session, approval_id: int, kind: str, actor: str, note: str = "") -> None:
    email = ClientEmailRepository(db).latest_related(RELATED, approval_id)
    if email is not None:
        ClientEmailRepository(db).add_action(ClientEmailAction(client_email_id=email.id, action=kind, note=note,
                                                               actor_email=actor))


# ---------------------------------------------------------------- admin actions
def request(db: Session, actor: User, body: ClientApprovalRequestIn) -> ClientApprovalOut:
    assignment, user, party = _assignment(db, body.assignment_id)
    if body.end_date < body.start_date:
        raise InvalidInput("The range can't end before it starts")
    if body.start_date < assignment.start_date or (assignment.end_date and body.end_date > assignment.end_date):
        raise InvalidInput("The range must fall within the assignment's dates")
    policy = resolve_policy(db, assignment_id=assignment.id, as_of=body.start_date)
    if not policy.get("require_client_approval"):
        raise InvalidInput(f"{party.name} doesn't require client approval: internally approved hours are billed")
    repo = ClientApprovalRepository(db)
    if repo.overlapping(assignment.id, body.start_date, body.end_date):
        raise Conflict("Another client approval already covers some of these days. Withdraw it first")
    pieces = _internal(db, assignment.id, body.start_date, body.end_date)
    if not pieces:
        raise InvalidInput("There are no internally approved hours in this range yet")
    channel = body.channel or _channel(policy.get("approval_channel"))
    if channel != ApprovalChannel.PORTAL:
        client_emails.require_mail()
    regular, overtime = regular_and_overtime(pieces)
    approval = ClientApproval(assignment_id=assignment.id, start_date=body.start_date, end_date=body.end_date,
                              channel=channel, status=ApprovalStatus.REQUESTED, internal_regular_minutes=regular,
                              internal_overtime_minutes=overtime, requested_by_email=actor.email)
    repo.stage(approval)
    for d in day_rows(pieces):
        repo.stage(ClientApprovalDay(client_approval_id=approval.id, work_date=d.work_date,
                                     regular_minutes=d.regular_minutes, overtime_minutes=d.overtime_minutes))
    c = _Ctx(approval, assignment, user, party)
    if channel != ApprovalChannel.PORTAL:
        send_email(db, c, actor.email)  # commits
    else:
        repo.save()
    return _out(db, c)


def _editable(c: _Ctx) -> None:
    if c.approval.status in (ApprovalStatus.CONFIRMED, ApprovalStatus.WITHDRAWN):
        raise Conflict(f"This approval is {c.approval.status}")


def record_received(db: Session, actor: User, approval_id: int, body: ClientApprovalReceivedIn) -> ClientApprovalOut:
    """What the client approved, as an admin read it (email, signed timesheet or portal)."""
    c = _ctx(db, approval_id)
    _editable(c)
    contact = ContactRepository(db).get(body.approver_contact_id)
    if contact is None or contact.party_id != c.party.id:
        raise NotFound("Contact not found")
    if not (contact.active and contact.can_approve):
        raise InvalidInput(f"{contact.name} isn't marked \"can approve\" for {c.party.name}")
    a = c.approval
    a.client_regular_minutes, a.client_overtime_minutes = body.regular_minutes, body.overtime_minutes
    a.approver_contact_id, a.approver_name, a.approver_email = contact.id, contact.name, contact.email or ""
    a.note, a.status, a.received_at = body.note.strip(), ApprovalStatus.RECEIVED, datetime.now(timezone.utc)
    _action(db, a.id, ClientEmailActionKind.REPLY_RECORDED, actor.email, a.note)
    ClientApprovalRepository(db).save()
    return _out(db, c)


def add_evidence(db: Session, actor: User, approval_id: int, data: bytes, filename: str) -> ClientApprovalOut:
    c = _ctx(db, approval_id)
    if c.approval.status == ApprovalStatus.WITHDRAWN:
        raise Conflict("This approval is withdrawn")
    mime, ext = images.check_evidence_upload(data)
    key = storage.save_company_file(
        c.approval.company_id, f"client-approvals/{c.approval.id}/{hashlib.sha256(data).hexdigest()[:16]}{ext}", data)
    repo = ClientApprovalRepository(db)
    repo.stage(ClientApprovalEvidence(client_approval_id=c.approval.id, file_key=key, mime_type=mime,
                                      filename=Path(filename or f"evidence{ext}").name[:255],
                                      uploaded_by_email=actor.email))
    _action(db, c.approval.id, ClientEmailActionKind.EVIDENCE_UPLOADED, actor.email, filename)
    repo.save()
    return _out(db, c)


def evidence_file(db: Session, approval_id: int, evidence_id: int) -> storage.StoredFile:
    c = _ctx(db, approval_id)
    e = ClientApprovalRepository(db).get_evidence(evidence_id)
    file = storage.read_file(e.file_key, e.mime_type, e.filename) if e and e.client_approval_id == c.approval.id else None
    if file is None:
        raise NotFound("Evidence not found")
    return file


def _confirm(db: Session, c: _Ctx, actor: User | str, by: str) -> None:
    a = c.approval
    a.status, a.confirmed_at, a.confirmed_by_email = ApprovalStatus.CONFIRMED, datetime.now(timezone.utc), by
    ClientApprovalRepository(db).cancel_links(a.id, a.confirmed_at)
    audit.record_policy(db, actor, AuditAction.CLIENT_APPROVAL_CONFIRMED, _label(c), a.id, {
        "start_date": a.start_date.isoformat(), "end_date": a.end_date.isoformat(), "channel": a.channel,
        "regular_minutes": a.client_regular_minutes, "overtime_minutes": a.client_overtime_minutes,
        "approver": f"{a.approver_name} <{a.approver_email}>"}, company_id=a.company_id)


def confirm(db: Session, actor: User, approval_id: int) -> ClientApprovalOut:
    c = _ctx(db, approval_id)
    if c.approval.status != ApprovalStatus.RECEIVED:
        raise Conflict("Only a received approval can be confirmed")
    found = problems(db, c)
    if found:
        raise InvalidInput(found[0])
    _confirm(db, c, actor, actor.email)
    db.commit()
    return _out(db, c)


def dispute(db: Session, actor: User, approval_id: int, note: str) -> ClientApprovalOut:
    c = _ctx(db, approval_id)
    _editable(c)
    c.approval.status, c.approval.note = ApprovalStatus.DISPUTED, note.strip()
    audit.record_policy(db, actor, AuditAction.CLIENT_APPROVAL_DISPUTED, _label(c), c.approval.id,
                        {"note": c.approval.note})
    db.commit()
    return _out(db, c)


def withdraw(db: Session, actor: User, approval_id: int, note: str) -> ClientApprovalOut:
    """Set the approval aside (its links stop working) so a new request can cover its dates."""
    c = _ctx(db, approval_id)
    if c.approval.status == ApprovalStatus.WITHDRAWN:
        raise Conflict("This approval is already withdrawn")
    before = c.approval.status
    c.approval.status = ApprovalStatus.WITHDRAWN
    ClientApprovalRepository(db).cancel_links(c.approval.id, datetime.now(timezone.utc))
    audit.record_policy(db, actor, AuditAction.CLIENT_APPROVAL_WITHDRAWN, _label(c), c.approval.id,
                        {"status": {"from": before, "to": ApprovalStatus.WITHDRAWN}, "note": note.strip()})
    db.commit()
    return _out(db, c)


# ---------------------------------------------------------------- the one-click link (5b)
def _from_token(db: Session, token: str) -> tuple[ApprovalLink, _Ctx]:
    """The link and its approval, scoping `db` to the link's company. Unknown → 404."""
    with unscoped(db):
        link = ClientApprovalRepository(db).link_by_hash(_hash(token))
    if link is None:
        raise NotFound("This link isn't valid")
    scope_to_company(db, link.company_id)
    return link, _ctx(db, link.client_approval_id)


def _state(link: ApprovalLink, c: _Ctx, now: datetime) -> str:
    if link.used_at is not None:
        if c.approval.status == ApprovalStatus.DISPUTED:
            return "changes_requested"
        return "approved" if c.approval.status in (ApprovalStatus.RECEIVED, ApprovalStatus.CONFIRMED) else "used"
    if link.cancelled_at is not None or as_utc(link.expires_at) <= now or c.approval.status not in (
            ApprovalStatus.REQUESTED, ApprovalStatus.REMINDED):
        return "expired"
    return "open"


def public_view(db: Session, token: str) -> PublicApprovalOut:
    link, c = _from_token(db, token)
    now = datetime.now(timezone.utc)
    state = _state(link, c, now)
    if state == "open":
        _action(db, c.approval.id, ClientEmailActionKind.LINK_CLICKED, "")
        db.commit()
    a = c.approval
    company = CompanyRepository(db).get(a.company_id)
    repo = PurchaseOrderRepository(db)
    po_numbers = []
    for po_id in repo.pos_of_assignments([a.assignment_id])[a.assignment_id]:
        po = repo.get(po_id)
        v = repo.versions([po_id])[po_id][-1] if po else None
        if po and v and v.start_date <= a.end_date and v.end_date >= a.start_date:
            po_numbers.append(po.number)
    return PublicApprovalOut(
        company_name=(company.display_name or company.name) if company else "", person_name=_who(c.user),
        client_name=c.party.name, start_date=a.start_date, end_date=a.end_date,
        days=[ApprovalDayOut(work_date=d.work_date, regular_minutes=d.regular_minutes,
                             overtime_minutes=d.overtime_minutes) for d in ClientApprovalRepository(db).days(a.id)],
        regular_minutes=a.internal_regular_minutes, overtime_minutes=a.internal_overtime_minutes,
        po_numbers=sorted(po_numbers), requested_by=a.requested_by_email, expires_at=as_utc(link.expires_at),
        state=state)


def _use(db: Session, token: str, body: PublicApprovalIn) -> tuple[_Ctx, datetime]:
    link, c = _from_token(db, token)
    now = datetime.now(timezone.utc)
    if _state(link, c, now) != "open" or not ClientApprovalRepository(db).use_link(link.id, now):
        raise Conflict("This link has already been used or has expired. Ask for a new one if needed")
    a = c.approval
    a.approver_name, a.approver_email = body.name.strip(), str(body.email).lower()
    contact = _can_approve(db, c.party.id, a.approver_email)
    a.approver_contact_id = contact.id if contact else None
    a.received_at = now
    return c, now


def public_approve(db: Session, token: str, body: PublicApprovalIn) -> PublicApprovalOut:
    """Approve exactly the hours shown. Confirmed at once when nothing stands in the way."""
    c, _ = _use(db, token, body)
    a = c.approval
    a.client_regular_minutes, a.client_overtime_minutes = a.internal_regular_minutes, a.internal_overtime_minutes
    a.status = ApprovalStatus.RECEIVED
    db.flush()
    if not problems(db, c):
        _confirm(db, c, f"{a.approver_name} <{a.approver_email}> ({LINK_ACTOR})", f"{a.approver_email} (link)")
    db.commit()
    return public_view(db, token)


def public_request_changes(db: Session, token: str, body: PublicChangesIn) -> PublicApprovalOut:
    c, _ = _use(db, token, body)
    a = c.approval
    a.status, a.note = ApprovalStatus.DISPUTED, body.note.strip()
    audit.record_policy(db, f"{a.approver_name} <{a.approver_email}> ({LINK_ACTOR})",
                        AuditAction.CLIENT_APPROVAL_DISPUTED, _label(c), a.id, {"note": a.note},
                        company_id=a.company_id)
    db.commit()
    return public_view(db, token)
