"""What is waiting for the admins, as counts for the admin tabs and as a summary email.

Waiting means: timesheet submissions not yet approved or sent back, pay-rate requests, advance
requests not yet decided, and approved advances not yet paid out.

On the company's summary days (Friday, Saturday and Sunday by default), from its summary hour in
its own time zone (Admin › Reminders), each admin gets one summary email that day, oldest item first. Who gets which
part follows the owner's Notifications settings: timesheets and pay rates go to admins with
timesheet emails on, advances to admins with advance emails on. When nobody is switched on for a
part, the owner gets it, so waiting items are never left unreported. Nothing is sent when
nothing is waiting. Claimed in reminder_log (once per admin per day), sent through the outbox.
"""
import logging
from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy.orm import Session

from app import mailer
from app.db import session_factory
from app.models import Advance, AdvanceStatus, Role, TimesheetStatus, TimesheetSubmission, User
from app.repositories.advances import AdvanceRepository
from app.repositories.companies import CompanyRepository
from app.repositories.reminders import ReminderRepository
from app.repositories.timesheets import TimesheetRepository
from app.repositories.users import UserRepository
from app.schemas import PendingCounts
from app.services import email_outbox
from app.services.notifications import _day, _hours, _link, _money, _name
from app.services.reminders import due_by_day
from app.tenancy import scope_to_company
from app.timeutil import as_utc

logger = logging.getLogger(__name__)

KIND = "admin_digest"
TIMESHEETS, ADVANCES = "timesheets", "advances"


@dataclass(frozen=True)
class Waiting:
    timesheets: list[tuple[TimesheetSubmission, User]]
    rate_requests: list[User]
    advances_to_approve: list[tuple[Advance, User]]
    advances_to_pay: list[tuple[Advance, User]]


def waiting(db: Session) -> Waiting:
    """Everything waiting on an admin, oldest first. Only active employees' items count."""
    advances = AdvanceRepository(db)
    return Waiting(
        timesheets=[(s, u) for s, u in TimesheetRepository(db).list_submissions_with_users((TimesheetStatus.SUBMITTED,))
                    if u.is_active],
        rate_requests=[u for u in UserRepository(db).list_rate_requests() if u.is_active],
        advances_to_approve=sorted(((a, u) for a, u in advances.list_with_users((AdvanceStatus.REQUESTED,))
                                    if u.is_active), key=lambda r: r[0].requested_at),
        advances_to_pay=sorted(((a, u) for a, u in advances.list_with_users((AdvanceStatus.APPROVED,))
                                if u.is_active), key=lambda r: as_utc(r[0].decided_at or r[0].requested_at)),
    )


def counts(db: Session) -> PendingCounts:
    w = waiting(db)
    return PendingCounts(timesheets=len(w.timesheets), rate_requests=len(w.rate_requests),
                         advances_to_approve=len(w.advances_to_approve), advances_to_pay=len(w.advances_to_pay))


# ---------------------------------------------------------------- the summary email
def _waiting(since: datetime | None, now: datetime, word: str = "waiting") -> str:
    """"waiting 3 days", "approved today", ..."""
    if since is None:
        return word
    days = (now - as_utc(since)).days
    return f"{word} today" if days < 1 else f"{word} 1 day" if days == 1 else f"{word} {days} days"


def _section(title: str, rows: list[str], link_path: str) -> list[str]:
    link = _link(link_path)
    return ["", f"{title} ({len(rows)})", *rows, *([f"  Open: {link}"] if link else [])]


def digest_lines(w: Waiting, parts: set[str], now: datetime) -> list[str] | None:
    """The summary for an admin who covers `parts`, or None when nothing in them is waiting."""
    sections: list[str] = []
    if TIMESHEETS in parts and w.timesheets:
        sections += _section("Timesheets waiting for approval", [
            f"  - {_name(u)}: {_day(s.first_day)} – {_day(s.last_day)}, {_hours(s.total_minutes)} "
            f"({_waiting(s.submitted_at, now)})" for s, u in w.timesheets], "/admin/approvals")
    if TIMESHEETS in parts and w.rate_requests:
        sections += _section("Pay-rate requests", [
            f"  - {_name(u)}: {_money(u.requested_hourly_rate_cents)}/h, {_money(u.requested_overtime_rate_cents)}/h "
            f"overtime ({_waiting(u.rate_requested_at, now)}) — they can't submit hours until this is decided"
            for u in w.rate_requests], "/admin/approvals")
    if ADVANCES in parts and w.advances_to_approve:
        sections += _section("Advance requests to approve or reject", [
            f"  - {_name(u)}: {_money(a.amount_cents)} {a.category} ({_waiting(a.requested_at, now)})"
            for a, u in w.advances_to_approve], "/admin/advances")
    if ADVANCES in parts and w.advances_to_pay:
        sections += _section("Approved advances not paid out yet", [
            f"  - {_name(u)}: {_money(a.amount_cents)} {a.category} ({_waiting(a.decided_at, now, 'approved, unpaid for')})"
            for a, u in w.advances_to_pay], "/admin/advances")
    if not sections:
        return None
    return ["Hi,", "", "These are still waiting for an admin, oldest first:", *sections,
            "", "You get this summary on the configured days until everything is decided."]


def _parts_by_admin(admins: list[User]) -> dict[int, set[str]]:
    """Which parts of the summary each admin gets: their Notifications switches, with the owner
    covering any part nobody is switched on for."""
    parts: dict[int, set[str]] = {}
    for a in admins:
        mine = {p for p, on in ((TIMESHEETS, a.notify_timesheets), (ADVANCES, a.notify_advances)) if on}
        if mine:
            parts[a.id] = mine
    owner = next((a for a in admins if a.role == Role.OWNER), None)
    if owner is not None:
        covered = set().union(*parts.values()) if parts else set()
        uncovered = {TIMESHEETS, ADVANCES} - covered
        if uncovered:
            parts[owner.id] = parts.get(owner.id, set()) | uncovered
    return parts


def send_admin_digests(today: date, now: datetime | None = None, company_ids: set[int] | None = None) -> int:
    """Queue today's summary for every admin (of `company_ids`, else of every active company) with
    something waiting in their parts. Returns how many were queued. Safe to call any number of times a day."""
    if not mailer.is_configured():
        return 0
    now = now or datetime.now(timezone.utc)
    queued = 0
    with session_factory()() as db:
        ids = [c.id for c in CompanyRepository(db).list_active() if company_ids is None or c.id in company_ids]
    # One company at a time, in a session scoped to it: each admin's summary only ever lists their
    # own company's waiting items.
    for company_id in ids:
        with session_factory()() as db:
            scope_to_company(db, company_id)
            admins = [a for a in UserRepository(db).list_admins() if a.is_active]
            w = waiting(db)
            claims = ReminderRepository(db)
            parts_by_admin = _parts_by_admin(admins)
            for admin in admins:
                parts = parts_by_admin.get(admin.id)
                lines = digest_lines(w, parts, now) if parts else None
                if lines is None or not claims.claim(admin, KIND, today):
                    continue
                total = ((len(w.timesheets) + len(w.rate_requests) if TIMESHEETS in parts else 0)
                         + (len(w.advances_to_approve) + len(w.advances_to_pay) if ADVANCES in parts else 0))
                email_outbox.queue_and_send([admin.email], f"Waiting for approval: {total} item{'s' if total != 1 else ''}",
                                            "\n".join(lines), kind=KIND, company_id=company_id)
                queued += 1
    if queued:
        logger.info("Queued %d admin summary email(s) for %s", queued, today)
    return queued


def send_if_due(now: datetime | None = None) -> int:
    """The mail worker's hook: send the summaries of every company whose summary time has come."""
    due = due_by_day(lambda c: (c.admin_digest_days, c.admin_digest_hour), now)
    return sum(send_admin_digests(day, now, ids) for day, ids in due.items())
