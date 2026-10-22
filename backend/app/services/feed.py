"""The employee's notifications feed: everything they have sent or started — timesheet batches,
weeks of expenses, advances, pay-rate requests — with its current status and whose move it is.

Nothing is stored for the feed: it is read from the same rows the other pages use, so it can
never disagree with them. Newest change first; the UI groups by `next_action`.
"""
from collections import defaultdict
from datetime import date, datetime, time, timezone
from itertools import groupby

from sqlalchemy.orm import Session

from app.models import Advance, AdvanceStatus, Receipt, ReceiptStatus, TimesheetStatus, TimesheetSubmission, User
from app.money import week_end_saturday
from app.repositories.advances import AdvanceRepository
from app.repositories.receipts import ReceiptRepository
from app.repositories.timesheets import TimesheetRepository
from app.schemas import FeedItem
from app.services import timesheets
from app.timeutil import as_utc


def _day(d: date) -> str:
    return d.strftime("%a %b %d").replace(" 0", " ")


def _range(first: date, last: date) -> str:
    return _day(first) if first == last else f"{_day(first)} – {_day(last)}"


def _money(cents: int | None) -> str:
    return "pay not set" if cents is None else f"${cents / 100:,.2f}"


def _hours(minutes: int) -> str:
    return f"{minutes / 60:g}h"


def _at(value: datetime | date | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return as_utc(value)
    return datetime.combine(value, time.min, tzinfo=timezone.utc)


def _latest(*values: datetime | date | None) -> datetime | None:
    known = [v for v in (_at(x) for x in values) if v is not None]
    return max(known) if known else None


# ---------------------------------------------------------------- timesheets
def _total_pay(s: TimesheetSubmission) -> int | None:
    parts = (s.regular_pay_cents, s.overtime_pay_cents)
    return None if any(p is None for p in parts) else sum(p for p in parts if p is not None)


def _submission_item(s: TimesheetSubmission, resubmitted: bool) -> FeedItem:
    first, last = s.first_day or s.week_start, s.last_day or week_end_saturday(s.week_start)
    common = dict(
        kind="timesheet", key=f"timesheet-{s.id}", title=f"Timesheet · {_range(first, last)}",
        detail=f"{_hours(s.total_minutes)} · {_money(_total_pay(s))}",
        status=s.status, link=f"/timesheets?week={s.week_start.isoformat()}",
        happened_at=_latest(s.submitted_at, s.decided_at),
    )
    if s.status == TimesheetStatus.SUBMITTED:
        return FeedItem(**common, status_label="Submitted", next_action="admin",
                        action="Waiting for the admin to approve it.")
    if s.status == TimesheetStatus.APPROVED:
        return FeedItem(**common, status_label="Approved", next_action="none", action="Approved. Nothing to do.")
    if resubmitted:
        return FeedItem(**common, status_label="Sent back", next_action="none", comment=s.admin_comment,
                        action="Sent back, and you've submitted those days again since.")
    return FeedItem(**common, status_label="Sent back", next_action="you", comment=s.admin_comment,
                    action="Fix the days the admin pointed out, then submit them again.")


def _timesheet_items(db: Session, user_id: int) -> list[FeedItem]:
    repo = TimesheetRepository(db)
    sent = [s for s in repo.list_submissions(user_id) if s.status != TimesheetStatus.DRAFT]
    items = [
        _submission_item(s, resubmitted=any(o.week_start == s.week_start and o.id > s.id for o in sent))
        for s in sent
    ]

    # Days logged but not submitted yet: one item per week, as on the Timesheets page.
    last_edit = {ws: max(as_utc(e.updated_at) for e in group)
                 for ws, group in groupby(repo.list_all(user_id), key=lambda e: e.week_start)}
    today = date.today()
    for row in timesheets.history(db, user_id):
        if row.submission_id is not None or row.first_day is None or row.last_day is None:
            continue
        common = dict(
            kind="timesheet", key=f"timesheet-draft-{row.week_start.isoformat()}",
            title=f"Timesheet · {_range(row.first_day, row.last_day)}",
            detail=f"{_hours(row.total_minutes)} · {_money(row.total_pay_cents)}",
            status="draft", status_label="Not submitted", link=f"/timesheets?week={row.week_start.isoformat()}",
            happened_at=last_edit.get(row.week_start),
        )
        if row.first_day > today:
            items.append(FeedItem(**common, next_action="none",
                                  action="Future days. Submit them once they've been worked."))
        else:
            items.append(FeedItem(**common, next_action="you",
                                  action="Attach the approved timesheet and submit these days for approval."))
    return items


# ---------------------------------------------------------------- expenses
def _expense_week_item(week_start: date | None, receipts: list[Receipt]) -> FeedItem:
    counts: dict[str, int] = defaultdict(int)
    for r in receipts:
        state = "submitted" if r.submitted_at is not None else r.status
        counts[state] += 1
    to_review = counts[ReceiptStatus.NEEDS_REVIEW] + counts[ReceiptStatus.FAILED]
    to_submit = counts[ReceiptStatus.CONFIRMED]
    total = sum(r.total_cents for r in receipts if r.status == ReceiptStatus.CONFIRMED)

    parts = [f"{n} {label}" for n, label in (
        (counts["submitted"], "submitted"), (to_submit, "confirmed, not submitted"),
        (to_review, "to review"), (counts[ReceiptStatus.PROCESSING], "being read"),
    ) if n]
    title = (f"Expenses · week of {_day(week_start)}" if week_start else "Expenses · no date yet")
    common = dict(
        kind="expenses", key=f"expenses-{week_start.isoformat() if week_start else 'undated'}", title=title,
        detail=f"{', '.join(parts)} · {_money(total)}",
        happened_at=_latest(*(r.updated_at for r in receipts), *(r.submitted_at for r in receipts)),
    )
    if to_review:
        return FeedItem(**common, status="needs_review", status_label="Needs review", next_action="you",
                        action=f"Check what the AI read on {to_review} receipt{'s' if to_review > 1 else ''} and confirm.",
                        link="/receipts")
    week_link = f"/report?week={week_start.isoformat()}" if week_start else "/report"
    if to_submit:
        return FeedItem(**common, status="confirmed", status_label="Not submitted", next_action="you",
                        action="Submit this week's expenses from the Weekly report.", link=week_link)
    if counts[ReceiptStatus.PROCESSING]:
        return FeedItem(**common, status="processing", status_label="Reading", next_action="none",
                        action="The AI is reading your upload. Check back in a moment.", link="/receipts")
    return FeedItem(**common, status="submitted", status_label="Submitted", next_action="none",
                    action="Submitted to the admin. Nothing to do.", link=week_link)


def _expense_items(db: Session, user_id: int) -> list[FeedItem]:
    by_week: dict[date | None, list[Receipt]] = defaultdict(list)
    for r in ReceiptRepository(db).list_for_user(user_id):
        by_week[r.week_start].append(r)
    return [_expense_week_item(ws, rs) for ws, rs in by_week.items()]


# ---------------------------------------------------------------- advances
_ADVANCE = {
    AdvanceStatus.REQUESTED: ("Requested", "admin", "Waiting for the admin to approve it."),
    AdvanceStatus.APPROVED: ("Approved", "admin", "Approved. Waiting for the admin to pay it out."),
    AdvanceStatus.REJECTED: ("Rejected", "none", "The admin turned this request down."),
    AdvanceStatus.SETTLED: ("Settled", "none", "Fully repaid. Nothing to do."),
}


def _advance_item(a: Advance) -> FeedItem:
    if a.status == AdvanceStatus.PAID:
        label, nxt, action = "Paid out", "you", f"Paid out. {_money(a.balance_cents)} still to repay."
    else:
        label, nxt, action = _ADVANCE[a.status]
    return FeedItem(
        kind="advance", key=f"advance-{a.id}", title=f"Advance · {a.category}",
        detail=f"{_money(a.amount_cents)}" + (f" · {a.reason}" if a.reason else ""),
        status=a.status, status_label=label, next_action=nxt, action=action, comment=a.admin_comment,
        link="/overview", happened_at=_latest(a.requested_at, a.decided_at, a.paid_on, *(r.created_at for r in a.repayments)),
    )


# ---------------------------------------------------------------- pay rates
def _rate_item(user: User) -> FeedItem | None:
    common = dict(kind="pay_rates", key="pay-rates", title="Pay rates", link="/timesheets")
    if user.requested_hourly_rate_cents is not None:
        return FeedItem(**common, status="requested", status_label="Requested", next_action="admin",
                        detail=f"{_money(user.requested_hourly_rate_cents)}/h, "
                               f"{_money(user.requested_overtime_rate_cents)}/h overtime",
                        action="Waiting for the admin to approve your new rates.", happened_at=_at(user.rate_requested_at))
    if user.rate_admin_comment:
        return FeedItem(**common, status="rejected", status_label="Not approved", next_action="you",
                        detail="Your last rate request was not approved.", comment=user.rate_admin_comment,
                        action="Request your pay rates again under Pay rates.", happened_at=None)
    if user.hourly_rate_cents is None:
        return FeedItem(**common, status="missing", status_label="Not set", next_action="you",
                        detail="You need approved pay rates before you can submit hours.",
                        action="Request your hourly and overtime rates under Pay rates.", happened_at=None)
    return None  # approved and nothing pending: nothing to report


# ---------------------------------------------------------------- the feed
def my_feed(db: Session, user: User) -> list[FeedItem]:
    items = [*_timesheet_items(db, user.id), *_expense_items(db, user.id),
             *(_advance_item(a) for a in AdvanceRepository(db).list_for_user(user.id))]
    rate = _rate_item(user)
    if rate is not None:
        items.append(rate)
    # Newest first; undated items (e.g. "rates not set") go on top, since they block other work.
    epoch = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(items, key=lambda i: (i.happened_at is None, i.happened_at or epoch), reverse=True)
