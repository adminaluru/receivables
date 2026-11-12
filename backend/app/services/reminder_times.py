"""Admin › Reminders (Phase 3 Step 11): when the company's own reminder emails go out, in its own
time zone. The employees' timesheet reminder (services/reminders.py) and the admins' "waiting for
approval" summary (services/admin_digest.py) each have days and an hour. The owner and admins set
them; changes are audited. The app's own client emails (approval reminders, accepted agent emails)
go out once a day at client_send_hour in each CLIENT's time zone, optionally on weekdays only
(P6-18, services/daily_messages.py). The time zone itself is the owner's alone (Company page), because it also
drives invoice dates, due dates and deadlines. A new company starts from the .env defaults."""
from sqlalchemy.orm import Session

from app.config import DAY_CODES
from app.models import AuditAction, Company, User
from app.repositories.companies import CompanyRepository
from app.schemas import ReminderTimesIn, ReminderTimesOut
from app.services import audit
from app.services.company_billing import get_company


def _codes(days: list[str]) -> str:
    """["fri", "thu", "fri"] -> "thu,fri", in week order."""
    return ",".join(d for d in DAY_CODES if d in days)


def _days(value: str) -> list[str]:
    return [d for d in value.split(",") if d]


def out(company: Company) -> ReminderTimesOut:
    return ReminderTimesOut(
        timesheet_reminder_days=_days(company.timesheet_reminder_days),
        timesheet_reminder_hour=company.timesheet_reminder_hour,
        admin_digest_days=_days(company.admin_digest_days), admin_digest_hour=company.admin_digest_hour,
        client_send_hour=company.client_send_hour, client_weekdays_only=company.client_weekdays_only,
        time_zone=company.time_zone,
    )


def get(db: Session, actor: User) -> ReminderTimesOut:
    return out(get_company(db, actor.company_id))


def update(db: Session, actor: User, body: ReminderTimesIn) -> ReminderTimesOut:
    company = get_company(db, actor.company_id)
    new = {"timesheet_reminder_days": _codes(body.timesheet_reminder_days),
           "timesheet_reminder_hour": body.timesheet_reminder_hour,
           "admin_digest_days": _codes(body.admin_digest_days), "admin_digest_hour": body.admin_digest_hour}
    if body.client_send_hour is not None:
        new["client_send_hour"] = body.client_send_hour
    if body.client_weekdays_only is not None:
        new["client_weekdays_only"] = body.client_weekdays_only
    changes = audit.diff(**{k: (getattr(company, k), v) for k, v in new.items()})
    if changes:
        for k, v in new.items():
            setattr(company, k, v)
        audit.record_policy(db, actor, AuditAction.REMINDER_TIMES_SET, "Company: reminder times", None, changes)
        CompanyRepository(db).save()
    return out(company)
