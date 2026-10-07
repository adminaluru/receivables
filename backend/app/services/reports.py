"""Spend report use cases (weekly, and monthly for the overview). Deterministic — no LLM does arithmetic."""
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.money import week_end_saturday, week_start_sunday
from app.repositories.reports import ReportRepository
from app.schemas import CategoryTotal, DayTotal, WeeklyReport, WeekSummary, WeekTotal

TREND_WEEKS = 8


def weekly_report(db: Session, user_id: int, any_day_in_week: date) -> WeeklyReport:
    repo = ReportRepository(db)
    ws = week_start_sunday(any_day_in_week)

    total, count = repo.week_total_and_count(user_id, ws)
    per_day = repo.week_by_day(user_id, ws)
    first_trend_week = ws - timedelta(weeks=TREND_WEEKS - 1)
    weekly = repo.totals_by_week(user_id, first_trend_week - timedelta(weeks=1), ws)

    days = [ws + timedelta(days=i) for i in range(7)]
    trend_weeks = [first_trend_week + timedelta(weeks=i) for i in range(TREND_WEEKS)]

    return WeeklyReport(
        week_start=ws,
        week_end=week_end_saturday(ws),
        total_cents=total,
        receipt_count=count,
        previous_week_total_cents=weekly.get(ws - timedelta(weeks=1), 0),
        pending_review_count=repo.unconfirmed_count(user_id),
        unsubmitted_count=repo.unsubmitted_count(user_id, ws),
        by_category=[CategoryTotal(category=c, amount_cents=a) for c, a in repo.week_by_category(user_id, ws)],
        by_day=[DayTotal(day=d, amount_cents=per_day.get(d, 0)) for d in days],
        trend=[WeekTotal(week_start=w, total_cents=weekly.get(w, 0)) for w in trend_weeks],
    )


@dataclass(frozen=True)
class MonthExpenses:
    """Confirmed receipts dated within one calendar month."""
    by_week: dict[date, int]        # week_start -> cents
    total_cents: int
    receipt_count: int
    by_category: list[CategoryTotal]
    pending_review_count: int


def month_expenses(db: Session, user_id: int, first: date, last: date) -> MonthExpenses:
    repo = ReportRepository(db)
    weekly = repo.totals_by_week_between(user_id, first, last)
    return MonthExpenses(
        by_week={ws: cents for ws, (cents, _n) in weekly.items()},
        total_cents=sum(cents for cents, _n in weekly.values()),
        receipt_count=sum(n for _c, n in weekly.values()),
        by_category=[CategoryTotal(category=c, amount_cents=a) for c, a in repo.by_category_between(user_id, first, last)],
        pending_review_count=repo.unconfirmed_count(user_id),
    )


def list_weeks(db: Session, user_id: int) -> list[WeekSummary]:
    return [
        WeekSummary(week_start=ws, week_end=week_end_saturday(ws), total_cents=t, receipt_count=n)
        for ws, t, n in ReportRepository(db).all_weeks(user_id)
    ]
