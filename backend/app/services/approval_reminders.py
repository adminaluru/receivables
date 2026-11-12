"""Automatic client approval reminders (Phase 3 Step 5), checked by the mail worker every minute.

A requested (or reminded) approval on an email or signed-timesheet channel gets a reminder once
approval_reminder_every_days have passed since its last email, at most client_approvals.MAX_REMINDERS.
Days are the company's (its time zone).

Since P6-18 a due reminder does not go out at once: it becomes a waiting item
(services/daily_messages.py) and goes out at the client's daily send time, gathered with the
contact's other waiting items into one email. There is never more than one waiting item per
approval (the database refuses a second). The reminder is counted, and its one-click link made,
only when it actually goes out. An admin who cancels a waiting reminder skips that one only: the
next one comes due approval_reminder_every_days after the cancel. Portal approvals are never
emailed.
"""
import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app import mailer
from app.db import session_factory
from app.models import ApprovalChannel, ApprovalStatus, WaitingMessage, WaitingStatus
from app.policy.resolve import resolve_policy
from app.repositories.client_approvals import ClientApprovalRepository
from app.repositories.companies import CompanyRepository
from app.services import client_approvals, daily_messages
from app.tenancy import scope_to_company
from app.timeutil import as_utc

logger = logging.getLogger(__name__)
SENDER = "system (approval reminders)"


def _last(approval, cancelled_at: datetime | None) -> datetime:
    """When the approval was last emailed, or its last waiting reminder cancelled or dropped."""
    last = as_utc(approval.last_sent_at or approval.requested_at)
    return max(last, as_utc(cancelled_at)) if cancelled_at is not None else last


def _due(approval, every_days: int, today: date, tz: ZoneInfo, cancelled_at: datetime | None = None) -> bool:
    last_day = _last(approval, cancelled_at).astimezone(tz).date()
    return (today - last_day).days >= every_days


def send_due(now: datetime | None = None) -> int:
    """Queue every reminder that is due for the daily send. Returns how many were queued."""
    if not mailer.is_configured():
        return 0
    now = now or datetime.now(timezone.utc)
    with session_factory()() as db:  # a system session: every company's open approvals
        waiting = [(a.id, a.company_id) for a in ClientApprovalRepository(db).by_status(
            (ApprovalStatus.REQUESTED, ApprovalStatus.REMINDED))
            if a.channel != ApprovalChannel.PORTAL and a.reminders_sent < client_approvals.MAX_REMINDERS]
    queued = 0
    for approval_id, company_id in waiting:
        try:
            queued += _queue(approval_id, company_id, now)
        except Exception:  # one bad approval never stops the others
            logger.exception("Approval reminder %s failed", approval_id)
    return queued


def _queue(approval_id: int, company_id: int, now: datetime) -> int:
    with session_factory()() as db:
        scope_to_company(db, company_id)
        key = daily_messages.approval_key(approval_id)
        if daily_messages.is_waiting(db, key):
            return 0  # already waiting: the same item goes out at the daily send
        company = CompanyRepository(db).get(company_id)
        tz = ZoneInfo(company.time_zone if company else "UTC")
        today = now.astimezone(tz).date()
        c = client_approvals.reminder_context(db, approval_id)
        a = c.approval
        every = int(resolve_policy(db, assignment_id=a.assignment_id, as_of=today).get("approval_reminder_every_days"))
        cancelled = db.scalar(select(func.max(WaitingMessage.closed_at)).where(
            WaitingMessage.dedupe_key == key,
            WaitingMessage.status.in_((WaitingStatus.CANCELLED, WaitingStatus.DROPPED))))
        if not _due(a, every, today, tz, cancelled):
            return 0
        return 1 if daily_messages.queue_approval_reminder(db, c.party.id, approval_id, now) else 0
