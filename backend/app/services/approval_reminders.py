"""Automatic client approval reminders (Phase 3 Step 5), checked by the mail worker every minute.

A requested (or reminded) approval on an email or signed-timesheet channel gets a reminder once
approval_reminder_every_days have passed since its last email, at most client_approvals.MAX_REMINDERS,
each with a new one-click link. The first reminder goes To only; from escalation_after_days after
it, reminders copy in the escalation contact. Days are the company's (its time zone). Each reminder
is claimed first (client_approvals.reminders_sent), so restarts or several app processes never
send it twice. Portal approvals are never emailed.
"""
import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app import mailer
from app.db import session_factory
from app.models import ApprovalChannel, ApprovalStatus
from app.policy.resolve import resolve_policy
from app.repositories.client_approvals import ClientApprovalRepository
from app.repositories.companies import CompanyRepository
from app.services import client_approvals
from app.tenancy import scope_to_company

logger = logging.getLogger(__name__)
SENDER = "system (approval reminders)"


def _due(approval, every_days: int, today: date, tz: ZoneInfo) -> bool:
    last = approval.last_sent_at or approval.requested_at
    last_day = last.astimezone(tz).date() if last.tzinfo else last.replace(tzinfo=timezone.utc).astimezone(tz).date()
    return (today - last_day).days >= every_days


def send_due(now: datetime | None = None) -> int:
    """Send every reminder that is due. Returns how many went out."""
    if not mailer.is_configured():
        return 0
    now = now or datetime.now(timezone.utc)
    with session_factory()() as db:  # a system session: every company's open approvals
        waiting = [(a.id, a.company_id) for a in ClientApprovalRepository(db).by_status(
            (ApprovalStatus.REQUESTED, ApprovalStatus.REMINDED))
            if a.channel != ApprovalChannel.PORTAL and a.reminders_sent < client_approvals.MAX_REMINDERS]
    sent = 0
    for approval_id, company_id in waiting:
        try:
            sent += _remind(approval_id, company_id, now)
        except Exception:  # one bad approval never stops the others
            logger.exception("Approval reminder %s failed", approval_id)
    return sent


def _remind(approval_id: int, company_id: int, now: datetime) -> int:
    with session_factory()() as db:
        scope_to_company(db, company_id)
        company = CompanyRepository(db).get(company_id)
        tz = ZoneInfo(company.time_zone if company else "UTC")
        today = now.astimezone(tz).date()
        c = client_approvals._ctx(db, approval_id)
        a = c.approval
        every = int(resolve_policy(db, assignment_id=a.assignment_id, as_of=today).get("approval_reminder_every_days"))
        if not _due(a, every, today, tz):
            return 0
        n = a.reminders_sent
        if not ClientApprovalRepository(db).claim_reminder(a.id, n, now):
            return 0
        db.refresh(a)
        client_approvals.send_email(db, c, SENDER, reminder=n + 1, today=today, now=now)
        if a.first_reminder_on is None:
            a.first_reminder_on = today
            ClientApprovalRepository(db).save()
        return 1
