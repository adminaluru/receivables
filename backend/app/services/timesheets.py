"""Timesheet use cases: log hours, set pay rates, attach screenshots of the approved timesheet,
submit days for approval, and the admin's approve / send-back decision.

A day may hold several entries, one per assignment and type (e.g. 4 h for client A + 4 h for
client B). Pay and the regular/overtime split use each day's total, so pay is the same however a
day is split (D-18); a day is submitted, locked and sent back whole.

A week can be submitted in several batches. Each submission takes the days logged since the
last one (e.g. Mon–Wed, later Thu–Fri) and becomes its own row for the admin:

    draft ──submit──► submitted ──approve──► approved (its days locked for good)
                          │
                          └──send back──► returned (its days unlocked; screenshots carried to the next draft)

The regular/overtime split rule lives in `app.hours`; money maths in `app.money`.
"""
import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from itertools import groupby

from sqlalchemy.orm import Session

from app import storage
from app.config import get_settings
from app.errors import Conflict, InvalidInput, NotFound
from app.hours import split_totals, split_week
from app.images import check_attachment_upload, mime_for
from app.models import (
    Assignment, EntryType, TimeEntry, TimesheetAttachment, TimesheetStatus, TimesheetSubmission, User,
)
from app.money import pay_cents, week_end_saturday, week_start_sunday
from app.repositories.parties import AssignmentRepository
from app.repositories.timesheets import TimesheetRepository
from app.repositories.users import UserRepository
from app.schemas import (
    MyAssignmentOut, PayRates, RateRequestIn, RateRequestReview, RateStatus, TimeEntryIn, TimeEntryOut,
    TimesheetAttachmentOut, TimesheetDay, TimesheetHistoryRow, TimesheetReview, TimesheetSubmissionOut, TimesheetWeek,
    TimesheetWeekIn,
)
from app.services import purchase_orders
from app.services.policies import company_today

MAX_ATTACHMENTS_PER_SUBMISSION = 10
_LOCKING = (TimesheetStatus.SUBMITTED, TimesheetStatus.APPROVED)
_VISIBLE_TO_ADMIN = (TimesheetStatus.SUBMITTED, TimesheetStatus.APPROVED, TimesheetStatus.RETURNED)


# ---------------------------------------------------------------- helpers
def _limits() -> tuple[int | None, int]:
    """(daily, weekly) regular-time limits in minutes. Daily is None unless configured (weekly-only OT)."""
    s = get_settings()
    daily = s.timesheet_daily_regular_hours
    return (None if daily is None else daily * 60), s.timesheet_weekly_regular_hours * 60


def _locked(submissions: list[TimesheetSubmission]) -> list[TimesheetSubmission]:
    return [s for s in submissions if s.status in _LOCKING]


def _new_hours_split(day_minutes: list[int], include: list[bool],
                     locked_subs: list[TimesheetSubmission]) -> tuple[int, int]:
    """Regular/overtime minutes owed for days NOT yet in a locked submission.

    Overtime depends on the whole week, but submitted hours and pay are frozen. So a new batch is
    the week's split over (locked days + these days) MINUS what earlier submissions already
    froze. Adding a forgotten Monday after Tue–Sat (40h) were submitted therefore makes the new
    batch 0h regular + 8h overtime — the week stays 40h regular + 8h overtime in total.
    Never negative: submissions are decided oldest-first, so locked ones always come first.
    """
    daily_limit, weekly_limit = _limits()
    regular, overtime = split_totals([m if inc else 0 for m, inc in zip(day_minutes, include, strict=True)],
                                     daily_limit, weekly_limit)
    return (regular - sum(s.regular_minutes for s in locked_subs),
            overtime - sum(s.overtime_minutes for s in locked_subs))


def _require_sunday(week_start: date) -> None:
    if week_start_sunday(week_start) != week_start:
        raise InvalidInput("week_start must be a Sunday")


def _sum_or_none(*values: int | None) -> int | None:
    """Total of known amounts; None if any part is unknown (a rate was not set)."""
    return None if any(v is None for v in values) else sum(v for v in values if v is not None)


def _pay(minutes: int, rate_cents: int | None) -> int | None:
    """Pay for minutes at a rate. Zero minutes cost nothing even when no rate is set."""
    if minutes == 0:
        return 0
    return None if rate_cents is None else pay_cents(minutes, rate_cents)


def _rates(db: Session, user_id: int) -> PayRates:
    user = UserRepository(db).get(user_id)
    if user is None:
        raise NotFound("User not found")
    return PayRates(hourly_rate_cents=user.hourly_rate_cents, overtime_rate_cents=user.overtime_rate_cents)


def _attachments(submission: TimesheetSubmission | None) -> list[TimesheetAttachmentOut]:
    return [TimesheetAttachmentOut.model_validate(a) for a in submission.attachments] if submission else []


def _submission_out(s: TimesheetSubmission) -> TimesheetSubmissionOut:
    return TimesheetSubmissionOut(
        id=s.id, user_id=s.user_id, week_start=s.week_start, week_end=week_end_saturday(s.week_start),
        first_day=s.first_day, last_day=s.last_day, days_worked=s.days_worked or 0, status=s.status,
        total_minutes=s.total_minutes, regular_minutes=s.regular_minutes, overtime_minutes=s.overtime_minutes,
        holiday_minutes=s.holiday_minutes or 0, time_off_minutes=s.time_off_minutes or 0,
        hourly_rate_cents=s.hourly_rate_cents, overtime_rate_cents=s.overtime_rate_cents,
        regular_pay_cents=s.regular_pay_cents, overtime_pay_cents=s.overtime_pay_cents,
        total_pay_cents=_sum_or_none(s.regular_pay_cents, s.overtime_pay_cents),
        submitted_at=s.submitted_at, decided_at=s.decided_at, admin_comment=s.admin_comment,
        acknowledged_at=s.acknowledged_at, attachments=_attachments(s),
    )


def day_minutes(entries: list[TimeEntry]) -> dict[date, int]:
    """Each day's total minutes: what pay and the overtime split work on (D-18)."""
    out: dict[date, int] = {}
    for e in entries:
        out[e.work_date] = out.get(e.work_date, 0) + e.minutes
    return out


def _main_type(entries: list[TimeEntry]) -> str:
    """The type with the most minutes on the day; work wins a tie, then holiday."""
    if not entries:
        return EntryType.WORK
    totals = {t: sum(e.minutes for e in entries if e.entry_type == t) for t in EntryType.ALL}
    return max(EntryType.ALL, key=lambda t: (totals[t], -EntryType.ALL.index(t)))


def active_on(a: Assignment, day: date) -> bool:
    return a.start_date <= day and (a.end_date is None or a.end_date >= day)


def _client_names(db: Session, user_id: int) -> dict[int, str]:
    """{assignment id: client name} for the user's assignments."""
    return {a.id: p.name for a, p in AssignmentRepository(db).list_for_users([user_id])}


def entry_out(e: TimeEntry, clients: dict[int, str]) -> TimeEntryOut:
    return TimeEntryOut(
        id=e.id, work_date=e.work_date, assignment_id=e.assignment_id, internal=e.internal,
        client_name=clients.get(e.assignment_id, "") if e.assignment_id is not None else "",
        entry_type=e.entry_type, minutes=e.minutes, note=e.note, billable_override=e.billable_override,
    )


def _build_week(week_start: date, entries: list[TimeEntry], submissions: list[TimesheetSubmission],
                rates: PayRates, clients: dict[int, str]) -> TimesheetWeek:
    by_day: dict[date, list[TimeEntry]] = {}
    for e in entries:
        by_day.setdefault(e.work_date, []).append(e)
    totals = day_minutes(entries)
    days = [week_start + timedelta(days=i) for i in range(7)]
    minutes = [totals.get(d, 0) for d in days]
    daily_limit, weekly_limit = _limits()
    splits = split_week(minutes, daily_limit, weekly_limit)

    day_rows = []
    for d, m, s in zip(days, minutes, splits, strict=True):
        day_entries = by_day.get(d, [])
        # A day is submitted whole, so its entries share one submission.
        submission_id = next((e.submission_id for e in day_entries if e.submission_id is not None), None)
        day_rows.append(TimesheetDay(
            work_date=d, minutes=m, entry_type=_main_type(day_entries),
            regular_minutes=s.regular_minutes, overtime_minutes=s.overtime_minutes,
            submission_id=submission_id, locked=submission_id is not None, logged=bool(day_entries),
            entries=[entry_out(e, clients) for e in day_entries],
        ))

    # Pay = frozen pay of submitted batches + approved rates × hours not submitted yet
    # (computed exactly as the next submission will freeze them).
    pending = [d for d in day_rows if not d.locked]
    locked_subs = _locked(submissions)
    pending_regular, pending_overtime = _new_hours_split(minutes, [True] * 7, locked_subs)
    regular_pay = _sum_or_none(
        *(s.regular_pay_cents for s in locked_subs), _pay(pending_regular, rates.hourly_rate_cents)
    )
    overtime_pay = _sum_or_none(
        *(s.overtime_pay_cents for s in locked_subs), _pay(pending_overtime, rates.overtime_rate_cents)
    )
    draft = next((s for s in submissions if s.status == TimesheetStatus.DRAFT), None)
    return TimesheetWeek(
        week_start=week_start,
        week_end=week_end_saturday(week_start),
        days=day_rows,
        total_minutes=sum(minutes),
        regular_minutes=sum(s.regular_minutes for s in splits),
        overtime_minutes=sum(s.overtime_minutes for s in splits),
        daily_regular_minutes=daily_limit,
        weekly_regular_minutes=weekly_limit,
        pending_minutes=sum(d.minutes for d in pending),
        pending_attachments=_attachments(draft),
        submissions=[_submission_out(s) for s in submissions if s.status != TimesheetStatus.DRAFT],
        rates=rates,
        regular_pay_cents=regular_pay,
        overtime_pay_cents=overtime_pay,
        total_pay_cents=_sum_or_none(regular_pay, overtime_pay),
    )


def _load_week(db: Session, user_id: int, week_start: date) -> TimesheetWeek:
    repo = TimesheetRepository(db)
    return _build_week(week_start, repo.list_for_week(user_id, week_start),
                       repo.list_submissions_for_week(user_id, week_start), _rates(db, user_id),
                       _client_names(db, user_id))


def _history_rows(week: TimesheetWeek, locked_subs: list[TimesheetSubmission]) -> list[TimesheetHistoryRow]:
    """The week as history rows: each live submission (oldest first), then the days not submitted
    yet. Sent-back submissions are left out — their days are back among the unsubmitted ones."""
    rows = [
        TimesheetHistoryRow(
            submission_id=s.id, week_start=s.week_start, week_end=s.week_end, first_day=s.first_day,
            last_day=s.last_day, days_worked=s.days_worked, total_minutes=s.total_minutes,
            regular_minutes=s.regular_minutes, overtime_minutes=s.overtime_minutes, status=s.status,
            regular_pay_cents=s.regular_pay_cents, overtime_pay_cents=s.overtime_pay_cents,
            total_pay_cents=s.total_pay_cents,
        )
        for s in week.submissions
        if s.status in _LOCKING
    ]
    pending = [d for d in week.days if not d.locked and d.logged]
    if pending:
        regular, overtime = _new_hours_split([d.minutes for d in week.days], [True] * 7, locked_subs)
        regular_pay = _pay(regular, week.rates.hourly_rate_cents)
        overtime_pay = _pay(overtime, week.rates.overtime_rate_cents)
        rows.append(TimesheetHistoryRow(
            submission_id=None, week_start=week.week_start, week_end=week.week_end,
            first_day=pending[0].work_date, last_day=pending[-1].work_date,
            days_worked=sum(1 for d in pending if d.minutes > 0),
            total_minutes=regular + overtime, regular_minutes=regular, overtime_minutes=overtime,
            status=TimesheetStatus.DRAFT, regular_pay_cents=regular_pay, overtime_pay_cents=overtime_pay,
            total_pay_cents=_sum_or_none(regular_pay, overtime_pay),
        ))
    return rows


def _get_or_create_draft(db: Session, user_id: int, week_start: date) -> TimesheetSubmission:
    repo = TimesheetRepository(db)
    draft = repo.get_draft(user_id, week_start)
    if draft is None:
        draft = repo.add_submission(TimesheetSubmission(user_id=user_id, week_start=week_start))
    return draft


# ---------------------------------------------------------------- user: rates + hours
def _rate_status(user: User) -> RateStatus:
    requested = None
    if user.requested_hourly_rate_cents is not None or user.requested_overtime_rate_cents is not None:
        requested = PayRates(hourly_rate_cents=user.requested_hourly_rate_cents,
                             overtime_rate_cents=user.requested_overtime_rate_cents)
    return RateStatus(
        approved=PayRates(hourly_rate_cents=user.hourly_rate_cents, overtime_rate_cents=user.overtime_rate_cents),
        requested=requested, requested_at=user.rate_requested_at, admin_comment=user.rate_admin_comment or "",
    )


def get_rate_status(db: Session, user_id: int) -> RateStatus:
    user = UserRepository(db).get(user_id)
    if user is None:
        raise NotFound("User not found")
    return _rate_status(user)


def request_rates(db: Session, user: User, body: RateRequestIn) -> RateStatus:
    """Ask the admin for new pay rates. Nothing changes for pay until the admin approves.
    Submitted and approved timesheets keep the pay they were submitted with. Idempotent."""
    user.requested_hourly_rate_cents = body.hourly_rate_cents
    user.requested_overtime_rate_cents = body.overtime_rate_cents
    user.rate_requested_at = datetime.now(timezone.utc)
    user.rate_admin_comment = ""
    UserRepository(db).save()
    return _rate_status(user)


def cancel_rate_request(db: Session, user: User) -> RateStatus:
    user.requested_hourly_rate_cents = None
    user.requested_overtime_rate_cents = None
    user.rate_requested_at = None
    UserRepository(db).save()
    return _rate_status(user)


def weekly_timesheet(db: Session, user_id: int, any_day_in_week: date) -> TimesheetWeek:
    return _load_week(db, user_id, week_start_sunday(any_day_in_week))


def my_assignments(db: Session, user_id: int) -> list[MyAssignmentOut]:
    """The employee's own assignments, for the timesheet editor's client list: client and dates,
    never rates."""
    return [MyAssignmentOut(id=a.id, client_name=p.name, start_date=a.start_date, end_date=a.end_date)
            for a, p in AssignmentRepository(db).list_for_users([user_id])]


_TYPE_WORDS = {EntryType.WORK: "work", EntryType.HOLIDAY: "holiday", EntryType.TIME_OFF: "time-off"}


def _same_lines(sent: list[TimeEntryIn], kept: list[TimeEntry]) -> bool:
    def key(assignment_id: int | None, internal: bool, entry_type: str, minutes: int, note: str) -> tuple:
        return assignment_id or 0, internal, entry_type, minutes, note
    return (sorted(key(e.assignment_id, e.internal, e.entry_type, e.minutes, e.note.strip()) for e in sent)
            == sorted(key(e.assignment_id, e.internal, e.entry_type, e.minutes, e.note) for e in kept))


def save_week(db: Session, user_id: int, body: TimesheetWeekIn) -> TimesheetWeek:
    """Replace the week's not-yet-submitted entries with `body`. Submitted days are kept as they
    are: they may be omitted from the body or sent unchanged, but not changed.

    Each entry's assignment must be one of the user's own, active that day; a day has at most one
    entry per assignment and type. A line re-sent with the same day, assignment and type keeps its
    row, so its id and any admin override survive. Idempotent: the same body always yields the same rows."""
    ws = body.week_start
    _require_sunday(ws)
    repo = TimesheetRepository(db)
    existing: dict[date, list[TimeEntry]] = {}
    for e in repo.list_for_week(user_id, ws):
        existing.setdefault(e.work_date, []).append(e)
    locked_days = {d for d, es in existing.items() if any(e.submission_id is not None for e in es)}
    assignments = {a.id: (a, p.name) for a, p in AssignmentRepository(db).list_for_users([user_id])}

    seen: set[tuple[date, int | None, str]] = set()
    sent: dict[date, list[TimeEntryIn]] = {}
    for e in body.entries:
        if week_start_sunday(e.work_date) != ws:
            raise InvalidInput(f"{e.work_date} is not in the week starting {ws}")
        slot = (e.work_date, e.assignment_id, e.entry_type)
        if slot in seen:
            client = assignments[e.assignment_id][1] if e.assignment_id in assignments else "no client"
            raise InvalidInput(f"{e.work_date} has two {_TYPE_WORDS[e.entry_type]} lines for {client}. "
                               "Put the hours on one line")
        seen.add(slot)
        sent.setdefault(e.work_date, []).append(e)

    for d in locked_days:
        if d in sent and not _same_lines(sent[d], existing[d]):
            raise Conflict(f"{d} has already been submitted and can't be changed")

    editable = [e for e in body.entries if e.work_date not in locked_days]
    for e in editable:
        if e.assignment_id is None:
            continue
        found = assignments.get(e.assignment_id)
        if found is None:
            raise InvalidInput("Pick one of your own assignments, or Internal")
        if not active_on(found[0], e.work_date):
            raise InvalidInput(f"Your assignment with {found[1]} isn't active on {e.work_date}")

    # An entry sent with 0 minutes is kept: the user logged the day as not worked, and it is
    # submitted and locked like any other day. Only days left out of the body are blank.
    repo.replace_unsubmitted(user_id, ws, [
        TimeEntry(user_id=user_id, work_date=e.work_date, week_start=ws, assignment_id=e.assignment_id,
                  internal=e.internal, minutes=e.minutes, entry_type=e.entry_type, note=e.note.strip())
        for e in editable
    ])
    return _load_week(db, user_id, ws)


def history(db: Session, user_id: int) -> list[TimesheetHistoryRow]:
    """Every submission, plus each week's not-yet-submitted days, newest week first."""
    repo = TimesheetRepository(db)
    rates = _rates(db, user_id)
    clients = _client_names(db, user_id)
    submissions: dict[date, list[TimesheetSubmission]] = {}
    for s in repo.list_submissions(user_id):
        submissions.setdefault(s.week_start, []).append(s)

    weeks = [
        _history_rows(_build_week(ws, list(group), submissions.get(ws, []), rates, clients),
                      _locked(submissions.get(ws, [])))
        for ws, group in groupby(repo.list_all(user_id), key=lambda e: e.week_start)
    ]
    return [row for rows in reversed(weeks) for row in rows]


@dataclass(frozen=True)
class MonthHours:
    """Hours and pay for the days of one calendar month (weeks keyed by their Sunday)."""
    regular_by_week: dict[date, int]
    overtime_by_week: dict[date, int]
    approved_minutes: int
    submitted_minutes: int
    not_submitted_minutes: int
    regular_pay_cents: int | None
    overtime_pay_cents: int | None


def _spread(days: list[tuple[date, int]], regular_total: int) -> dict[date, tuple[int, int]]:
    """Spread a batch's regular minutes over its days in date order; the rest of each day is overtime."""
    out: dict[date, tuple[int, int]] = {}
    left = regular_total
    for d, m in sorted(days):
        regular = min(m, max(left, 0))
        left -= regular
        out[d] = (regular, m - regular)
    return out


def month_hours(db: Session, user_id: int, first: date, last: date) -> MonthHours:
    """Hours and pay for the days dated first..last, consistent with the week view (each day's
    entries summed first):
    * submitted/approved batches use their FROZEN hours and pay (exact when the whole batch is in the
      month; a batch in a week that straddles the month boundary is split by its days, at its frozen rates);
    * days not submitted yet use the same rule as the week view (the week so far minus what was
      frozen) at the user's current approved rates."""
    rates = _rates(db, user_id)
    repo = TimesheetRepository(db)
    regular_by_week: dict[date, int] = {}
    overtime_by_week: dict[date, int] = {}
    by_status = {TimesheetStatus.APPROVED: 0, TimesheetStatus.SUBMITTED: 0, TimesheetStatus.DRAFT: 0}
    regular_pays: list[int | None] = []
    overtime_pays: list[int | None] = []

    def add(ws: date, status: str, regular: int, overtime: int, regular_pay: int | None, overtime_pay: int | None) -> None:
        regular_by_week[ws] = regular_by_week.get(ws, 0) + regular
        overtime_by_week[ws] = overtime_by_week.get(ws, 0) + overtime
        by_status[status] += regular + overtime
        regular_pays.append(regular_pay)
        overtime_pays.append(overtime_pay)

    ws = week_start_sunday(first)
    while ws <= last:
        entries = [e for e in repo.list_for_week(user_id, ws) if e.minutes > 0]
        locked = {s.id: s for s in _locked(repo.list_submissions_for_week(user_id, ws))}

        for sid, s in locked.items():
            days = list(day_minutes([e for e in entries if e.submission_id == sid]).items())
            split = _spread(days, s.regular_minutes)
            inside = [d for d, _ in days if first <= d <= last]
            if not inside:
                continue
            regular = sum(split[d][0] for d in inside)
            overtime = sum(split[d][1] for d in inside)
            if len(inside) == len(days):  # whole batch in this month: its frozen pay, exactly
                add(ws, s.status, regular, overtime, s.regular_pay_cents, s.overtime_pay_cents)
            else:
                add(ws, s.status, regular, overtime, _pay(regular, s.hourly_rate_cents), _pay(overtime, s.overtime_rate_cents))

        pending = list(day_minutes([e for e in entries if e.submission_id not in locked]).items())
        if pending:
            minutes = day_minutes(entries)
            week_minutes = [minutes.get(ws + timedelta(days=i), 0) for i in range(7)]
            pending_regular, _ = _new_hours_split(week_minutes, [True] * 7, list(locked.values()))
            split = _spread(pending, pending_regular)
            inside = [d for d, _ in pending if first <= d <= last]
            regular = sum(split[d][0] for d in inside)
            overtime = sum(split[d][1] for d in inside)
            if inside:
                add(ws, TimesheetStatus.DRAFT, regular, overtime,
                    _pay(regular, rates.hourly_rate_cents), _pay(overtime, rates.overtime_rate_cents))
        ws += timedelta(weeks=1)

    return MonthHours(
        regular_by_week=regular_by_week,
        overtime_by_week=overtime_by_week,
        approved_minutes=by_status[TimesheetStatus.APPROVED],
        submitted_minutes=by_status[TimesheetStatus.SUBMITTED],
        not_submitted_minutes=by_status[TimesheetStatus.DRAFT],
        regular_pay_cents=_sum_or_none(*regular_pays),
        overtime_pay_cents=_sum_or_none(*overtime_pays),
    )


# ---------------------------------------------------------------- user: screenshots + submit
def add_attachment(db: Session, user_id: int, week_start: date, data: bytes, filename: str) -> TimesheetWeek:
    """Attach a file (screenshot, PDF or Word document) to the week's next submission.
    Idempotent per file bytes."""
    _require_sunday(week_start)
    _mime, ext = check_attachment_upload(data)
    repo = TimesheetRepository(db)
    draft = _get_or_create_draft(db, user_id, week_start)

    digest = hashlib.sha256(data).hexdigest()
    if repo.find_attachment_by_hash(draft.id, digest) is None:
        if len(draft.attachments) >= MAX_ATTACHMENTS_PER_SUBMISSION:
            raise InvalidInput(f"At most {MAX_ATTACHMENTS_PER_SUBMISSION} files per submission")
        key = storage.save_image(draft.company_id, user_id, digest, ext, data, kind=f"timesheets/{week_start.isoformat()}")
        repo.add_attachment(TimesheetAttachment(
            company_id=draft.company_id, submission_id=draft.id, image_path=key, image_sha256=digest, original_filename=filename[:255],
        ))
        db.expire(draft)  # reload the attachments list
    return _load_week(db, user_id, week_start)


def _own_attachment(db: Session, user_id: int, week_start: date, attachment_id: int) -> TimesheetAttachment:
    attachment = TimesheetRepository(db).get_attachment(attachment_id)
    sub = attachment.submission if attachment else None
    if sub is None or sub.user_id != user_id or sub.week_start != week_start:
        raise NotFound("Screenshot not found")
    return attachment


def _delete_attachment(db: Session, attachment: TimesheetAttachment) -> None:
    """Remove the row; remove the file only if no other row (e.g. a sent-back submission) uses it."""
    repo = TimesheetRepository(db)
    path, submission = attachment.image_path, attachment.submission
    repo.delete_attachment(attachment)
    db.expire(submission)  # reload the attachments list
    if repo.count_attachments_with_path(path) == 0:
        storage.delete_image(path)


def remove_attachment(db: Session, user_id: int, week_start: date, attachment_id: int) -> TimesheetWeek:
    attachment = _own_attachment(db, user_id, week_start, attachment_id)
    if attachment.submission.status != TimesheetStatus.DRAFT:
        raise Conflict("This file was submitted and can't be removed")
    _delete_attachment(db, attachment)
    return _load_week(db, user_id, week_start)


def attachment_file(db: Session, user_id: int, week_start: date, attachment_id: int) -> storage.StoredFile:
    return _existing_file(_own_attachment(db, user_id, week_start, attachment_id))


def submit_week(db: Session, user_id: int, week_start: date) -> TimesheetWeek:
    """Submit every day up to today logged since the last submission, with the screenshots
    attached so far. Future days can be logged but never submitted: they stay as drafts until
    their date arrives. Hours, rates and pay are frozen for the admin. A second call with
    nothing new is rejected. "Today" is the company's date (its time zone), never the server's: on a
    server in UTC, an evening in Chicago is already tomorrow."""
    _require_sunday(week_start)
    repo = TimesheetRepository(db)
    user = UserRepository(db).get(user_id)
    if user is None:
        raise NotFound("User not found")
    today = company_today(db, user.company_id)
    unsubmitted = [e for e in repo.list_for_week(user_id, week_start) if e.submission_id is None]
    pending_entries = [e for e in unsubmitted if e.work_date <= today]
    if not pending_entries:
        if unsubmitted:
            raise InvalidInput("Future dates can't be submitted yet — submit those days once they've been worked")
        raise InvalidInput("There are no new hours to submit for this week")
    draft = repo.get_draft(user_id, week_start)
    if draft is None or not draft.attachments:
        raise InvalidInput("Attach the approved timesheet (a screenshot, PDF or Word document) before submitting")
    submissions = repo.list_submissions_for_week(user_id, week_start)

    # Hours owed for these days in the context of the whole week, minus what earlier batches froze.
    week = _load_week(db, user_id, week_start)
    pending_dates = {e.work_date for e in pending_entries}
    days = [d for d in week.days if d.work_date in pending_dates]
    include = [d.locked or d.work_date in pending_dates for d in week.days]
    regular, overtime = _new_hours_split([d.minutes for d in week.days], include, _locked(submissions))

    # Pay is frozen now, so an approved rate is required — an approved timesheet always shows its pay.
    rates = week.rates
    if (regular > 0 and rates.hourly_rate_cents is None) or (overtime > 0 and rates.overtime_rate_cents is None):
        raise InvalidInput("Your pay rates need admin approval before you can submit hours. "
                           "Request them under Pay rates; the admin will approve them.")

    for entry in pending_entries:
        entry.submission_id = draft.id
    draft.status = TimesheetStatus.SUBMITTED
    draft.first_day, draft.last_day = days[0].work_date, days[-1].work_date
    draft.days_worked = sum(1 for d in days if d.minutes > 0)  # logged 0-hour days are not "worked"
    draft.total_minutes, draft.regular_minutes, draft.overtime_minutes = regular + overtime, regular, overtime
    # The type changes billing only: pay above counts every minute, whatever its type (D-18).
    draft.holiday_minutes = sum(e.minutes for e in pending_entries if e.entry_type == EntryType.HOLIDAY)
    draft.time_off_minutes = sum(e.minutes for e in pending_entries if e.entry_type == EntryType.TIME_OFF)
    draft.hourly_rate_cents = rates.hourly_rate_cents
    draft.overtime_rate_cents = rates.overtime_rate_cents
    draft.regular_pay_cents = _pay(regular, rates.hourly_rate_cents)
    draft.overtime_pay_cents = _pay(overtime, rates.overtime_rate_cents)
    draft.submitted_at = datetime.now(timezone.utc)
    draft.decided_at, draft.decided_by_id, draft.admin_comment = None, None, ""
    repo.save(draft)
    return _load_week(db, user_id, week_start)


def unacknowledged_returns(db: Session, user_id: int) -> list[TimesheetSubmissionOut]:
    """Submissions the admin sent back that the user hasn't acknowledged yet, oldest first.
    The app shows them in a pop-up that only closes once each one is acknowledged."""
    return [_submission_out(s) for s in TimesheetRepository(db).list_submissions(user_id)
            if s.status == TimesheetStatus.RETURNED and s.acknowledged_at is None]


def acknowledge_return(db: Session, user_id: int, submission_id: int) -> TimesheetSubmissionOut:
    """The user has read the admin's comment. Idempotent: acknowledging again keeps the first time."""
    repo = TimesheetRepository(db)
    submission = repo.get_submission(submission_id)
    if submission is None or submission.user_id != user_id or submission.status != TimesheetStatus.RETURNED:
        raise NotFound("Sent-back submission not found")
    if submission.acknowledged_at is None:
        submission.acknowledged_at = datetime.now(timezone.utc)
        repo.save(submission)
    return _submission_out(submission)


# ---------------------------------------------------------------- admin
def _review(submission: TimesheetSubmission, user: User) -> TimesheetReview:
    return TimesheetReview(**_submission_out(submission).model_dump(), user_email=user.email, user_name=user.full_name)


def review_queue(db: Session, status: str = TimesheetStatus.SUBMITTED) -> list[TimesheetReview]:
    if status not in _VISIBLE_TO_ADMIN:
        raise InvalidInput(f"status must be one of {', '.join(_VISIBLE_TO_ADMIN)}")
    return [_review(s, u) for s, u in TimesheetRepository(db).list_submissions_with_users((status,))]


def user_submissions(db: Session, user_id: int) -> list[TimesheetReview]:
    """Every submission a user has sent (never drafts), newest first."""
    rows = TimesheetRepository(db).list_submissions_with_users(_VISIBLE_TO_ADMIN, user_id=user_id)
    return [_review(s, u) for s, u in reversed(rows)]


def _visible(db: Session, submission_id: int) -> tuple[TimesheetSubmission, User]:
    """A submission the user has actually sent. Drafts are never shown to the admin."""
    row = TimesheetRepository(db).get_submission_with_user(submission_id)
    if row is None or row[0].status not in _VISIBLE_TO_ADMIN:
        raise NotFound("Submission not found")
    return row


def get_review(db: Session, submission_id: int) -> TimesheetReview:
    """One submission, with what its hours do to their purchase orders (Phase 3 Step 4). Neither a
    PO's hold nor block ever stops approval for pay: the warning says what happens to billing."""
    submission, user = _visible(db, submission_id)
    review = _review(submission, user)
    review.po_warnings = purchase_orders.approval_warnings(
        db, submission.id, submission.status == TimesheetStatus.SUBMITTED, review.first_day, review.last_day,
        TimesheetRepository(db).submission_assignment_ids(submission.id), company_today(db, user.company_id))
    return review


def review_attachment_file(db: Session, submission_id: int, attachment_id: int) -> storage.StoredFile:
    submission, _user = _visible(db, submission_id)
    attachment = TimesheetRepository(db).get_attachment(attachment_id)
    if attachment is None or attachment.submission_id != submission.id:
        raise NotFound("Screenshot not found")
    return _existing_file(attachment)


def _decide(db: Session, submission_id: int, admin: User, status: str, comment: str) -> TimesheetSubmission:
    submission, _user = _visible(db, submission_id)
    if submission.status != TimesheetStatus.SUBMITTED:
        raise Conflict(f"This submission is already {submission.status}")
    submission.status = status
    submission.decided_at = datetime.now(timezone.utc)
    submission.decided_by_id = admin.id
    submission.admin_comment = comment.strip()
    return submission


def _earlier_pending(db: Session, submission: TimesheetSubmission) -> bool:
    return any(s.status == TimesheetStatus.SUBMITTED and s.id < submission.id
               for s in TimesheetRepository(db).list_submissions_for_week(submission.user_id, submission.week_start))


def approve(db: Session, submission_id: int, admin: User) -> TimesheetReview:
    """Approve exactly what was submitted (hours, rates and pay are frozen). Within a week,
    submissions are decided oldest-first, because each one's overtime builds on the earlier ones."""
    submission, _user = _visible(db, submission_id)
    if submission.status == TimesheetStatus.SUBMITTED and _earlier_pending(db, submission):
        raise Conflict("An earlier submission for this week is still waiting. Decide that one first.")
    submission = _decide(db, submission_id, admin, TimesheetStatus.APPROVED, "")
    TimesheetRepository(db).save(submission)
    return get_review(db, submission_id)


def send_back(db: Session, submission_id: int, admin: User, comment: str) -> TimesheetReview:
    """Return the submission with a comment. Its days unlock, and its screenshots are copied to
    the week's next draft so the user doesn't have to upload them again."""
    if not comment.strip():
        raise InvalidInput("Say what needs fixing so the user can correct it")
    submission = _decide(db, submission_id, admin, TimesheetStatus.RETURNED, comment)
    repo = TimesheetRepository(db)
    # Later pending batches of the same week froze overtime that counted this one's hours,
    # so they go back too (same comment) and the user resubmits the corrected days together.
    returned = [submission] + [
        s for s in repo.list_submissions_for_week(submission.user_id, submission.week_start)
        if s.status == TimesheetStatus.SUBMITTED and s.id > submission.id
    ]
    for later in returned[1:]:
        _decide(db, later.id, admin, TimesheetStatus.RETURNED, comment)
    for s in returned:
        repo.release_entries(s.id)
    repo.save(submission)

    draft = _get_or_create_draft(db, submission.user_id, submission.week_start)
    for s in returned:
        for a in s.attachments:
            if repo.find_attachment_by_hash(draft.id, a.image_sha256) is None:
                repo.add_attachment(TimesheetAttachment(
                    company_id=draft.company_id, submission_id=draft.id, image_path=a.image_path, image_sha256=a.image_sha256,
                    original_filename=a.original_filename,
                ))
    return get_review(db, submission_id)


# ---------------------------------------------------------------- admin: pay-rate requests
def list_rate_requests(db: Session) -> list[RateRequestReview]:
    out = []
    for u in UserRepository(db).list_rate_requests():
        status = _rate_status(u)
        assert status.requested is not None
        out.append(RateRequestReview(user_id=u.id, user_email=u.email, user_name=u.full_name,
                                     approved=status.approved, requested=status.requested,
                                     requested_at=u.rate_requested_at))
    return out


def _with_request(db: Session, user_id: int) -> User:
    user = UserRepository(db).get(user_id)
    if user is None or user.requested_hourly_rate_cents is None:
        raise NotFound("No pending rate request for this user")
    return user


def approve_rates(db: Session, user_id: int, seen: RateRequestIn) -> RateStatus:
    """Make the requested rates the approved ones. Only hours submitted from now on use them.
    `seen` is what the admin was shown: if the user changed the request since, nothing is approved."""
    user = _with_request(db, user_id)
    if (user.requested_hourly_rate_cents, user.requested_overtime_rate_cents) != (
            seen.hourly_rate_cents, seen.overtime_rate_cents):
        raise Conflict("The user changed this request after you opened it. Reload and review the new rates.")
    user.hourly_rate_cents = user.requested_hourly_rate_cents
    user.overtime_rate_cents = user.requested_overtime_rate_cents
    user.requested_hourly_rate_cents = user.requested_overtime_rate_cents = None
    user.rate_requested_at = None
    user.rate_admin_comment = ""
    UserRepository(db).save()
    return _rate_status(user)


def reject_rates(db: Session, user_id: int, comment: str) -> RateStatus:
    if not comment.strip():
        raise InvalidInput("Say why, so the user can request the right rates")
    user = _with_request(db, user_id)
    user.requested_hourly_rate_cents = user.requested_overtime_rate_cents = None
    user.rate_requested_at = None
    user.rate_admin_comment = comment.strip()
    UserRepository(db).save()
    return _rate_status(user)


def _existing_file(attachment: TimesheetAttachment) -> storage.StoredFile:
    file = storage.read_file(attachment.image_path, mime_for(attachment.image_path))
    if file is None:
        raise NotFound("Image file missing")
    return file
