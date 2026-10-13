"""Email alerts to admins when an employee submits a timesheet or expenses, or requests an advance.

Who receives them is chosen by the super admin, per admin and per kind (users.notify_timesheets /
notify_expenses / notify_advances; the super admin can include themselves). Emails go out through the same SMTP
settings as the website forms. Sending runs after the employee's request has finished (FastAPI
background task) with its own database session, and never raises: a mail problem never affects
the submission itself."""
import logging
from datetime import date

from sqlalchemy.orm import Session

from app import mailer
from app.config import get_settings
from app.db import session_factory
from app.errors import NotFound
from app.models import Advance, AuditAction, Role, TimesheetStatus, User
from app.repositories.receipts import ReceiptRepository
from app.repositories.timesheets import TimesheetRepository
from app.repositories.users import UserRepository
from app.schemas import NotificationSettingOut, NotificationSettings, NotificationUpdate
from app.services import audit

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- settings (super admin)
def settings(db: Session) -> NotificationSettings:
    admins = UserRepository(db).list_admins()
    return NotificationSettings(
        email_configured=mailer.is_configured(),
        admins=[NotificationSettingOut.model_validate(a) for a in admins],
    )


def update(db: Session, actor: User, admin_id: int, body: NotificationUpdate) -> NotificationSettingOut:
    """The super admin turns an admin's (or their own) submission emails on or off. Audited."""
    repo = UserRepository(db)
    target = repo.get(admin_id)
    if target is None or target.role not in Role.ADMINS:
        raise NotFound("Admin not found")
    changes = audit.diff(notify_timesheets=(target.notify_timesheets, body.notify_timesheets),
                         notify_expenses=(target.notify_expenses, body.notify_expenses),
                         notify_advances=(target.notify_advances, body.notify_advances))
    if changes:
        target.notify_timesheets, target.notify_expenses = body.notify_timesheets, body.notify_expenses
        target.notify_advances = body.notify_advances
        audit.record(db, actor, AuditAction.EDITED, target, changes)
        repo.save()
    return NotificationSettingOut.model_validate(target)


# ---------------------------------------------------------------- sending
def _recipients(db: Session, flag: str) -> list[str]:
    return [a.email for a in UserRepository(db).list_admins() if a.is_active and getattr(a, flag)]


def _link(path: str) -> str:
    base = get_settings().app_base_url.strip().rstrip("/")
    return f"{base}{path}" if base else ""


def _day(d: date | None) -> str:
    return d.strftime("%a %b %d, %Y").replace(" 0", " ") if d else ""


def _money(cents: int | None) -> str:
    return "not set" if cents is None else f"${cents / 100:,.2f}"


def _hours(minutes: int) -> str:
    return f"{minutes / 60:g}h"


def _send(recipients: list[str], subject: str, lines: list[str]) -> None:
    if not recipients or not mailer.is_configured():
        return
    try:
        mailer.send(recipients, subject, "\n".join(lines))
    except Exception:  # SMTP or network problem: log it, the submission itself already succeeded
        logger.exception("Could not send admin notification: %s", subject)


def _name(user: User) -> str:
    return user.full_name or user.email


def timesheet_submitted(user_id: int, week_start: date) -> None:
    """Email admins who opted in about the employee's newest submission for that week."""
    with session_factory()() as db:
        recipients = _recipients(db, "notify_timesheets")
        if not recipients or not mailer.is_configured():
            return
        user = UserRepository(db).get(user_id)
        subs = [s for s in TimesheetRepository(db).list_submissions_for_week(user_id, week_start)
                if s.status == TimesheetStatus.SUBMITTED]
        if user is None or not subs:
            return
        s = subs[-1]
        pay = None if s.regular_pay_cents is None else s.regular_pay_cents + (s.overtime_pay_cents or 0)
        link = _link(f"/admin/timesheets/{s.id}")
        _send(recipients, f"Timesheet submitted: {_name(user)}, {_day(s.first_day)} – {_day(s.last_day)}", [
            f"{_name(user)} ({user.email}) submitted a timesheet for approval.",
            "",
            f"Days:      {_day(s.first_day)} – {_day(s.last_day)} ({s.days_worked} day{'s' if s.days_worked != 1 else ''})",
            f"Hours:     {_hours(s.total_minutes)} ({_hours(s.regular_minutes)} regular, {_hours(s.overtime_minutes)} overtime)",
            f"Pay:       {_money(pay)}",
            f"Screenshots attached: {len(s.attachments)}",
            "",
            f"Review and approve: {link}" if link else "Review it in Receivables under Approvals.",
        ])


def expenses_submitted(user_id: int, week_start: date, count: int) -> None:
    """Email admins who opted in that the employee submitted `count` receipts for that week."""
    if count <= 0:
        return
    with session_factory()() as db:
        recipients = _recipients(db, "notify_expenses")
        if not recipients or not mailer.is_configured():
            return
        user = UserRepository(db).get(user_id)
        if user is None:
            return
        submitted = ReceiptRepository(db).list_confirmed_in_week(user_id, week_start, submitted=True)
        total = sum(r.total_cents or 0 for r in submitted)
        link = _link(f"/admin/users/{user_id}?tab=spend")
        _send(recipients, f"Expenses submitted: {_name(user)}, week of {_day(week_start)}", [
            f"{_name(user)} ({user.email}) submitted {count} receipt{'s' if count != 1 else ''} "
            f"for the week of {_day(week_start)}.",
            "",
            f"Submitted receipts that week: {len(submitted)}, totalling {_money(total)}",
            "",
            f"View them: {link}" if link else "View them in Receivables: Users, then the employee, then Weekly spend.",
        ])


def advance_requested(advance_id: int) -> None:
    """Email admins who opted in that an employee asked for an advance."""
    with session_factory()() as db:
        recipients = _recipients(db, "notify_advances")
        if not recipients or not mailer.is_configured():
            return
        advance = db.get(Advance, advance_id)
        user = UserRepository(db).get(advance.user_id) if advance else None
        if advance is None or user is None:
            return
        link = _link("/admin/advances")
        _send(recipients, f"Advance requested: {_name(user)}, {_money(advance.amount_cents)} ({advance.category})", [
            f"{_name(user)} ({user.email}) requested an advance.",
            "",
            f"Amount:    {_money(advance.amount_cents)}",
            f"Category:  {advance.category}",
            f"Needed by: {_day(advance.needed_by) or 'not specified'}",
            f"Reason:    {advance.reason}",
            "",
            f"Approve or reject it: {link}" if link else "Approve or reject it in Receivables under Advances.",
        ])
