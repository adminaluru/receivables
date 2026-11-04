"""Timesheet reminder emails: on each company's reminder days (Thursday and Friday by default), from
its reminder hour in its own time zone (Admin › Reminders), every active employee gets one reminder
that day to submit their timesheet. The email lists what is still open — days logged but not submitted (in
any week), or no hours logged yet this week — or, when they are up to date, simply asks them to
make sure the week is in.

The mail worker (services/mail_worker.py) checks every minute. Each reminder is claimed in
reminder_log before it is queued, so restarts and several app processes never send it twice;
the outbox retries it if the mail server fails.
"""
import logging
from collections.abc import Callable
from datetime import date, datetime, timezone
from itertools import groupby
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app import mailer
from app.branding import PRODUCT_NAME
from app.config import weekdays
from app.db import session_factory
from app.models import Company, Role, TimesheetStatus, User
from app.money import week_end_saturday, week_start_sunday
from app.repositories.companies import CompanyRepository
from app.repositories.reminders import ReminderRepository
from app.repositories.timesheets import TimesheetRepository
from app.repositories.users import UserRepository
from app.services import email_outbox
from app.services.notifications import _day, _hours, _link

logger = logging.getLogger(__name__)

KIND = "timesheet"
SUBJECT = "Reminder: submit your timesheet"


def is_due(local_now: datetime, days: str, hour: int) -> bool:
    """A company's reminder goes out on its days ("thu,fri"), from its hour, in its own time zone."""
    return local_now.weekday() in weekdays(days) and local_now.hour >= hour


def due_by_day(schedule: Callable[[Company], tuple[str, int]], now: datetime | None = None) -> dict[date, set[int]]:
    """The active companies whose reminder time (days, hour from `schedule`) has come, grouped by
    the date it is in each company's own time zone: that date is the one each email is claimed for."""
    now = now or datetime.now(timezone.utc)
    due: dict[date, set[int]] = {}
    with session_factory()() as db:  # a system session: every company
        for company in CompanyRepository(db).list_active():
            local = now.astimezone(ZoneInfo(company.time_zone))
            if is_due(local, *schedule(company)):
                due.setdefault(local.date(), set()).add(company.id)
    return due


def reminder_lines(db: Session, user: User, today: date) -> list[str]:
    """This user's reminder for today: what is still open, or a plain reminder when nothing is."""
    repo = TimesheetRepository(db)
    entries = repo.list_all(user.id)
    unsubmitted = [e for e in entries if e.submission_id is None and e.work_date <= today]
    this_week = week_start_sunday(today)
    week_label = f"{_day(this_week)} – {_day(week_end_saturday(this_week))}"
    logged_this_week = any(e.week_start == this_week for e in entries) or any(
        s.week_start == this_week and s.status != TimesheetStatus.DRAFT for s in repo.list_submissions(user.id))

    first_name = user.full_name.split()[0] if user.full_name.strip() else ""
    lines = [f"Hi {first_name}," if first_name else "Hi,", "",
             f"This is your reminder: your timesheet for this week ({week_label}) must be submitted."]
    if unsubmitted:
        lines += ["", "Hours logged but not submitted yet:"]
        for _ws, group in groupby(unsubmitted, key=lambda e: e.week_start):
            days = list(group)
            lines.append(f"  - {_day(days[0].work_date)} – {_day(days[-1].work_date)}: "
                         f"{_hours(sum(d.minutes for d in days))}")
    if not logged_this_week:
        lines += ["", "You haven't logged any hours for this week yet."]
    if unsubmitted or not logged_this_week:
        lines += ["", "Log your hours, attach the approved timesheet and submit them for approval."]
    else:
        lines += ["", "Everything you've logged so far is submitted. Make sure the rest of the week is "
                      "logged and submitted too."]
    link = _link("/timesheets")
    lines += ["", f"Open your timesheet: {link}" if link else f"Open it in {PRODUCT_NAME} under Timesheets."]
    return lines


def send_timesheet_reminders(today: date, company_ids: set[int] | None = None) -> int:
    """Queue today's reminder for every active employee (of `company_ids`, else of every active
    company) who hasn't had it yet. Returns how many were queued. Safe to call any number of times a day."""
    if not mailer.is_configured():
        return 0
    queued = 0
    with session_factory()() as db:  # a system session: every company's employees, each email filed under theirs
        claims = ReminderRepository(db)
        active_companies = {c.id for c in CompanyRepository(db).list_active()}
        for user in UserRepository(db).list_by_role(Role.USER):
            if company_ids is not None and user.company_id not in company_ids:
                continue  # not this company's reminder time
            if not user.is_active or user.must_change_password or user.company_id not in active_companies:
                continue  # never signed in yet (the admin hands over their temporary password first), or suspended
            if not claims.claim(user, KIND, today):
                continue  # already sent today
            email_outbox.queue_and_send([user.email], SUBJECT, "\n".join(reminder_lines(db, user, today)),
                                        kind="timesheet_reminder", company_id=user.company_id)
            queued += 1
    if queued:
        logger.info("Queued %d timesheet reminder(s) for %s", queued, today)
    return queued


def send_if_due(now: datetime | None = None) -> int:
    """The mail worker's hook: send the reminders of every company whose reminder time has come."""
    due = due_by_day(lambda c: (c.timesheet_reminder_days, c.timesheet_reminder_hour), now)
    return sum(send_timesheet_reminders(day, ids) for day, ids in due.items())
