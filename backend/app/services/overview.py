"""The landing page: one calendar month of hours worked next to expenses, week by week.

Composes the timesheet and spend services; all maths stays in those (and app.hours / app.money).
"""
import calendar
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.money import week_end_saturday, week_start_sunday
from app.schemas import HoursByApproval, MonthlyOverview, OverviewWeek
from app.services import reports, timesheets


def month_bounds(any_day: date) -> tuple[date, date]:
    first = any_day.replace(day=1)
    return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])


def monthly_overview(db: Session, user_id: int, any_day_in_month: date) -> MonthlyOverview:
    first, last = month_bounds(any_day_in_month)
    hours = timesheets.month_hours(db, user_id, first, last)
    spend = reports.month_expenses(db, user_id, first, last)

    weeks = []
    ws = week_start_sunday(first)
    while ws <= last:
        weeks.append(OverviewWeek(
            week_start=ws,
            week_end=week_end_saturday(ws),
            regular_minutes=hours.regular_by_week.get(ws, 0),
            overtime_minutes=hours.overtime_by_week.get(ws, 0),
            expense_cents=spend.by_week.get(ws, 0),
        ))
        ws += timedelta(weeks=1)

    regular = sum(w.regular_minutes for w in weeks)
    overtime = sum(w.overtime_minutes for w in weeks)
    pay_parts = (hours.regular_pay_cents, hours.overtime_pay_cents)
    return MonthlyOverview(
        month_start=first,
        month_end=last,
        total_minutes=regular + overtime,
        regular_minutes=regular,
        overtime_minutes=overtime,
        regular_pay_cents=hours.regular_pay_cents,
        overtime_pay_cents=hours.overtime_pay_cents,
        total_pay_cents=None if None in pay_parts else sum(p for p in pay_parts if p is not None),
        hours_by_approval=HoursByApproval(
            approved_minutes=hours.approved_minutes,
            submitted_minutes=hours.submitted_minutes,
            not_submitted_minutes=hours.not_submitted_minutes,
        ),
        expense_cents=spend.total_cents,
        receipt_count=spend.receipt_count,
        pending_review_count=spend.pending_review_count,
        by_category=spend.by_category,
        weeks=weeks,
    )
