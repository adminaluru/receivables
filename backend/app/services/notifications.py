"""Email alerts to admins when an employee submits a timesheet or expenses, or requests an advance;
and to the employee when their timesheet is received, approved or sent back.

Who receives them is chosen by the owner, per admin and per kind (users.notify_timesheets /
notify_expenses / notify_advances; the owner can include themselves). Emails go out through the same SMTP
settings as the website forms. Sending runs after the employee's request has finished (FastAPI
background task) with its own database session, and never raises: a mail problem never affects
the submission itself. Every email goes through the outbox (services/email_outbox.py), so one the
mail server rejects is retried until it goes out."""
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime

from sqlalchemy.orm import Session

from app import mailer
from app.branding import PRODUCT_NAME
from app.config import get_settings
from app.db import session_factory
from app.errors import NotFound
from app.models import Advance, AuditAction, Role, TimesheetStatus, User
from app.repositories.companies import CompanyRepository
from app.repositories.parties import PartyRepository
from app.repositories.payments import PaymentRepository
from app.repositories.receipts import ReceiptRepository
from app.repositories.timesheets import TimesheetRepository
from app.repositories.users import UserRepository
from app.schemas import NotificationSettingOut, NotificationSettings, NotificationUpdate
from app.services import audit, email_outbox
from app.tenancy import scope_to_company
from app.timeutil import as_utc


# ---------------------------------------------------------------- settings (owner)
def settings(db: Session) -> NotificationSettings:
    admins = UserRepository(db).list_admins()
    return NotificationSettings(
        email_configured=mailer.is_configured(),
        admins=[NotificationSettingOut.model_validate(a) for a in admins],
    )


def update(db: Session, actor: User, admin_id: int, body: NotificationUpdate) -> NotificationSettingOut:
    """The owner turns an admin's (or their own) submission emails on or off. Audited."""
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


def _send(recipients: list[str], subject: str, lines: list[str], *, company_id: int, kind: str = "admin_alert") -> None:
    """Queue and send; if the mail server fails, the mail worker retries it. Never raises."""
    email_outbox.queue_and_send(recipients, subject, "\n".join(lines), kind, company_id=company_id)


@contextmanager
def _session_for(user_id: int) -> Iterator[tuple[Session, User | None]]:
    """A background session scoped to the user's company, so every lookup after this (who to
    email, their submissions) stays inside that company."""
    with session_factory()() as db:
        user = UserRepository(db).get(user_id)
        if user is not None:
            scope_to_company(db, user.company_id)
        yield db, user


def _name(user: User) -> str:
    return user.full_name or user.email


def timesheet_submitted(user_id: int, week_start: date) -> None:
    """Email admins who opted in about the employee's newest submission for that week."""
    with _session_for(user_id) as (db, user):
        recipients = _recipients(db, "notify_timesheets") if user is not None else []
        if not recipients or not mailer.is_configured():
            return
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
            f"Files attached: {len(s.attachments)}",
            "",
            f"Review and approve: {link}" if link else f"Review it in {PRODUCT_NAME} under Approvals.",
        ], company_id=user.company_id)


# ---------------------------------------------------------------- employee: timesheet status
def timesheet_status_to_employee(submission_id: int) -> None:
    """Tell the employee where their timesheet stands: received (submitted), approved, or sent
    back with the admin's comment. Always sent (no opt-in): it's about their own pay."""
    with session_factory()() as db:
        if not mailer.is_configured():
            return
        row = TimesheetRepository(db).get_submission_with_user(submission_id)
        if row is None or not row[1].is_active:
            return
        s, user = row
        days = f"{_day(s.first_day)} – {_day(s.last_day)}"
        pay = None if s.regular_pay_cents is None else s.regular_pay_cents + (s.overtime_pay_cents or 0)
        summary = [
            f"Days:      {days}",
            f"Hours:     {_hours(s.total_minutes)} ({_hours(s.regular_minutes)} regular, {_hours(s.overtime_minutes)} overtime)",
            f"Pay:       {_money(pay)}",
        ]
        link = _link(f"/timesheets?week={s.week_start.isoformat()}")
        hello = f"Hi {user.full_name.split()[0]}," if user.full_name.strip() else "Hi,"
        if s.status == TimesheetStatus.SUBMITTED:
            subject = f"Timesheet received: {days}"
            lines = [hello, "", "Your timesheet was submitted and is waiting for admin approval.", "", *summary, "",
                     "You'll get another email when it is approved or sent back."]
        elif s.status == TimesheetStatus.APPROVED:
            subject = f"Timesheet approved: {days}"
            lines = [hello, "", "Your timesheet was approved.", "", *summary]
        elif s.status == TimesheetStatus.RETURNED:
            subject = f"Timesheet sent back: {days}"
            lines = [hello, "", "Your timesheet was sent back by the admin and needs changes.", "",
                     f"What to fix: {s.admin_comment}", "", *summary, "",
                     "Those days are open again. Correct them and submit again."]
        else:
            return
        lines += ["", f"Open your timesheet: {link}" if link else f"Open it in {PRODUCT_NAME} under Timesheets."]
        _send([user.email], subject, lines, kind="timesheet_status", company_id=user.company_id)


# ---------------------------------------------------------------- owner: admins acting on admins
_ADMIN_ACTIONS = {
    "password_reset": ("Admin password reset", "reset the password of", "A new temporary password was emailed to "
                       "them (the admin who reset it doesn't see it). The account's previous password and "
                       "sessions no longer work."),
    "deactivated": ("Admin deactivated", "deactivated", "They are signed out and can't sign in until reactivated."),
    "reactivated": ("Admin reactivated", "reactivated", "They can sign in again."),
    "created": ("New admin", "created", "Their temporary password was emailed to them (the admin who created "
                "the account doesn't see it)."),
    "edited": ("Admin details edited", "edited", "Only the owner can change an admin's sign-in email."),
}


def describe_changes(changes: dict) -> str:
    """An audit-style diff as text: "full name: Ann Lee → Ann Smith"."""
    return "; ".join(f"{field.replace('_', ' ')}: {v['from'] or '(empty)'} → {v['to'] or '(empty)'}"
                     for field, v in changes.items())


def admin_acted_on_admin(actor_id: int, target_id: int, action: str, details: str = "") -> None:
    """Alert the owner when a regular admin creates, edits, resets the password of, deactivates or
    reactivates another admin (`details`: what changed, for an edit). Always sent (no opt-in): it's
    how the owner keeps watch over admins."""
    with _session_for(actor_id) as (db, actor):
        users = UserRepository(db)
        # Scoped to the actor's company: a target or owner elsewhere is simply not found.
        target, owner = (users.get(target_id), users.get_owner()) if actor is not None else (None, None)
        if (actor is None or target is None or owner is None or not owner.is_active
                or actor.role != Role.ADMIN or target.role != Role.ADMIN or action not in _ADMIN_ACTIONS):
            return
        title, verb, consequence = _ADMIN_ACTIONS[action]
        link = _link("/admin/audit")
        _send([owner.email], f"{title}: {_name(target)} (by {_name(actor)})", [
            f"{_name(actor)} ({actor.email}) {verb} the admin account of {_name(target)} ({target.email}).",
            *(["", f"Changed: {details}"] if details else []),
            "",
            consequence,
            "",
            "If you didn't expect this, check with both admins. The action is in the audit trail.",
            f"Audit trail: {link}" if link else f"See Audit in {PRODUCT_NAME}.",
        ], kind="admin_security", company_id=actor.company_id)


# ---------------------------------------------------------------- admins and owners: their own temporary password
# reason -> (subject, what happened, whom to tell if it was unexpected). {by}: who issued the
# password; {company}: the company's name; {product}: PRODUCT_NAME.
_TEMP_PASSWORD_EMAILS = {
    "created": ("Your new {product} admin account", "{by} created an admin account for you in {product}.",
                "your company's owner"),
    "reset": ("Your {product} password was reset",
              "{by} reset your {product} password. Your previous password and sessions no longer work.",
              "your company's owner"),
    "company_created": ("{company} is ready on {product}",
                        "{company} is set up on {product}, and you are its owner.", "the {product} team"),
    "owner_reset": ("Your {product} password was reset",
                    "{by} reset the password of your {company} owner account. Your previous password and "
                    "sessions no longer work.", "the {product} team"),
    "owner_assigned": ("You are now the owner of {company} on {product}",
                       "{by} made you the owner of {company} in {product}.", "the {product} team"),
}
PLATFORM_TEAM = f"The {PRODUCT_NAME} team"  # `by` for passwords issued by the platform (server scripts)


def temporary_password_message(db: Session, user: User, issued_by: str, password: str, expires_at: datetime,
                               reason: str) -> tuple[str, str]:
    """(subject, body) of the email giving `user` their temporary password. `db` is scoped to the
    user's company."""
    company = CompanyRepository(db).get(user.company_id)
    names = {"by": issued_by, "product": PRODUCT_NAME,
             "company": (company.display_name or company.name) if company else ""}
    subject, happened, tell = (part.format(**names) for part in _TEMP_PASSWORD_EMAILS[reason])
    link = _link("/signin")
    lines = [
        f"Hi {_name(user)},",
        "",
        happened,
        "",
        f"Email: {user.email}",
        f"Temporary password: {password}",
        "",
        f"It expires {as_utc(expires_at):%b %d, %Y at %H:%M} UTC. When you first sign in with it you'll "
        "choose your own password.",
        f"Sign in: {link}" if link else f"Sign in to {PRODUCT_NAME} with your email and this password.",
        "",
        f"If you didn't expect this email, tell {tell}.",
    ]
    return subject, "\n".join(lines)


def temporary_password(user_id: int, issued_by: str, password: str, expires_at: datetime, reason: str) -> bool:
    """Email an admin or owner the temporary password they were just given (`reason`: a key of
    _TEMP_PASSWORD_EMAILS). It is never shown to whoever issued it, and the outbox forgets the email's
    body once it has been sent or given up (contains_secret). True if it went out now; otherwise it
    stays queued and the mail worker retries it."""
    with _session_for(user_id) as (db, user):
        if user is None:
            return False
        subject, body = temporary_password_message(db, user, issued_by, password, expires_at, reason)
        return email_outbox.queue_and_send([user.email], subject, body, "temporary_password",
                                           company_id=user.company_id, contains_secret=True)


def expenses_submitted(user_id: int, week_start: date, count: int) -> None:
    """Email admins who opted in that the employee submitted `count` receipts for that week."""
    if count <= 0:
        return
    with _session_for(user_id) as (db, user):
        recipients = _recipients(db, "notify_expenses") if user is not None else []
        if not recipients or not mailer.is_configured():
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
            f"View them: {link}" if link else f"View them in {PRODUCT_NAME}: Users, then the employee, then Weekly spend.",
        ], company_id=user.company_id)


def payment_withdrawn(actor_id: int, payment_id: int) -> None:
    """Tell whoever recorded a payment that another admin voided it while it awaited its check.
    Always sent (no opt-in): the recorder would otherwise not know their entry is gone."""
    with _session_for(actor_id) as (db, actor):
        payment = PaymentRepository(db).get(payment_id) if actor is not None else None
        recorder = UserRepository(db).get(payment.recorded_by_id) if payment and payment.recorded_by_id else None
        if payment is None or recorder is None or recorder.id == actor.id or not recorder.is_active:
            return
        party = PartyRepository(db).get(payment.party_id)
        amount = f"{payment.currency} {payment.amount_cents / 100:,.2f}"
        link = _link("/admin/payments")
        _send([recorder.email], f"Payment #{payment.id} you recorded was voided by {_name(actor)}", [
            f"{_name(actor)} ({actor.email}) voided payment #{payment.id}, which you recorded and which was "
            "still awaiting its check.",
            "",
            f"Client:      {party.name if party else ''}",
            f"Amount:      {amount}",
            f"Received on: {_day(payment.received_on)}",
            f"Reason:      {payment.void_reason}",
            "",
            "If the payment was right, record it again; the void is in the audit trail.",
            f"Payments: {link}" if link else f"See Billing, then Payments, in {PRODUCT_NAME}.",
        ], company_id=actor.company_id)


def advance_requested(advance_id: int) -> None:
    """Email admins who opted in that an employee asked for an advance."""
    with session_factory()() as db:
        advance = db.get(Advance, advance_id)
        if advance is None:
            return
        scope_to_company(db, advance.company_id)  # the employee's company only, from here on
        user = UserRepository(db).get(advance.user_id)
        recipients = _recipients(db, "notify_advances")
        if user is None or not recipients or not mailer.is_configured():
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
            f"Approve or reject it: {link}" if link else f"Approve or reject it in {PRODUCT_NAME} under Advances.",
        ], company_id=advance.company_id)
