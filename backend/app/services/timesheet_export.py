"""Timesheet download for admins: one ZIP per employee and period (a month or a week) with

    daily-hours.csv   every entry logged in the period (a day may have several, one per assignment and
                      type): hours, assignment (client), type, the employee's note, submission status
    assignments.csv   the employee's assignments touching the period: client, engagement type,
                      pay-to party, dates (never bill rates)
    submissions.csv   each submission touching the period: days, regular/overtime hours, rates, pay,
                      status, dates and the admin's comment (hours and pay are as submitted)
    attachments/      the files (screenshots, PDFs, Word documents) attached to those submissions,
                      one folder per submission
    README.txt        who, which period, when it was generated

CSV files are UTF-8 with a byte-order mark so Excel opens them correctly, and cells that start like
a formula (= + - @) are prefixed with ' so a note can never run as a formula in Excel."""
import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app import storage
from app.errors import InvalidInput
from app.models import Assignment, EngagementType, EntryType, Party, TimeEntry, TimesheetStatus, TimesheetSubmission, User
from app.money import week_start_sunday
from app.repositories.parties import AssignmentRepository, PartyRepository
from app.repositories.timesheets import TimesheetRepository
from app.services.users import get_managed_user

MAX_DAYS = 366
_EXPORTED = (TimesheetStatus.SUBMITTED, TimesheetStatus.APPROVED, TimesheetStatus.RETURNED)
_STATUS_LABEL = {
    TimesheetStatus.SUBMITTED: "Waiting for approval",
    TimesheetStatus.APPROVED: "Approved",
    TimesheetStatus.RETURNED: "Sent back",
}
_TYPE_LABEL = {EntryType.WORK: "Work", EntryType.HOLIDAY: "Holiday", EntryType.TIME_OFF: "Time off"}
ENGAGEMENT_LABEL = {EngagementType.W2: "W2", EngagementType.C2C: "C2C", EngagementType.TEN99: "1099"}
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class Export:
    filename: str
    content: bytes


def _cell(value: object) -> object:
    """Neutralise spreadsheet formulas in text the employee typed."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def _csv(header: list[str], rows: list[list[object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows([[_cell(v) for v in row] for row in rows])
    return ("﻿" + buffer.getvalue()).encode("utf-8")


def _hours(minutes: int | None) -> str:
    return "" if minutes is None else f"{minutes / 60:.2f}"


def _money(cents: int | None) -> str:
    return "" if cents is None else f"{cents / 100:.2f}"


def _when(moment: datetime | None) -> str:
    return "" if moment is None else moment.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower() or "employee"


def _safe_filename(name: str, fallback: str) -> str:
    """Keep the uploaded name readable but safe inside a ZIP (no folders, no odd characters)."""
    stem = re.sub(r"[^A-Za-z0-9._ -]+", "_", Path(name).name).strip(" .")
    return stem[:80] or fallback


INTERNAL, NOT_ASSIGNED = "Internal", "Not assigned"


def _client(e: TimeEntry, clients: dict[int, str]) -> str:
    if e.assignment_id is not None:
        return clients.get(e.assignment_id, "")
    return INTERNAL if e.internal else NOT_ASSIGNED


def _daily_rows(entries: list[TimeEntry], by_id: dict[int, TimesheetSubmission],
                clients: dict[int, str]) -> list[list[object]]:
    rows: list[list[object]] = []
    for e in entries:
        sub = by_id.get(e.submission_id) if e.submission_id else None
        rows.append([
            e.work_date.isoformat(), e.work_date.strftime("%A"), week_start_sunday(e.work_date).isoformat(),
            _hours(e.minutes), _client(e, clients),
            _TYPE_LABEL.get(e.entry_type, e.entry_type), e.note,
            _STATUS_LABEL.get(sub.status, "") if sub else "Not submitted",
            sub.id if sub else "",
        ])
    rows.append(["Total", "", "", _hours(sum(e.minutes for e in entries)), "", "", "", "", ""])
    return rows


def _assignment_rows(assignments: list[tuple[Assignment, Party]], parties: dict[int, str]) -> list[list[object]]:
    return [[p.name, ENGAGEMENT_LABEL.get(a.engagement_type or "", "Not set"),
             parties.get(a.pay_to_party_id, "") if a.pay_to_party_id is not None else "",
             a.start_date.isoformat(), a.end_date.isoformat() if a.end_date else "Ongoing"]
            for a, p in assignments]


def _submission_rows(subs: list[TimesheetSubmission]) -> list[list[object]]:
    rows = []
    for s in subs:
        total_pay = None if s.regular_pay_cents is None and s.overtime_pay_cents is None \
            else (s.regular_pay_cents or 0) + (s.overtime_pay_cents or 0)
        rows.append([
            s.id, s.week_start.isoformat(), s.first_day.isoformat() if s.first_day else "",
            s.last_day.isoformat() if s.last_day else "", s.days_worked,
            _hours(s.total_minutes), _hours(s.regular_minutes), _hours(s.overtime_minutes),
            _money(s.hourly_rate_cents), _money(s.overtime_rate_cents),
            _money(s.regular_pay_cents), _money(s.overtime_pay_cents), _money(total_pay),
            _STATUS_LABEL.get(s.status, s.status), _when(s.submitted_at), _when(s.decided_at), s.admin_comment,
            len(s.attachments),
        ])
    return rows


def export_timesheets(db: Session, user_id: int, first: date, last: date) -> Export:
    if last < first:
        raise InvalidInput("The end date can't be before the start date")
    if (last - first).days + 1 > MAX_DAYS:
        raise InvalidInput(f"Choose a period of at most {MAX_DAYS} days")
    user: User = get_managed_user(db, user_id)
    repo = TimesheetRepository(db)
    entries = repo.list_between(user.id, first, last)
    subs = repo.list_submissions_overlapping(user.id, first, last, _EXPORTED)
    by_id = {s.id: s for s in subs}
    placements = AssignmentRepository(db).list_for_users([user.id])
    clients = {a.id: p.name for a, p in placements}
    touching = [(a, p) for a, p in placements if a.start_date <= last and (a.end_date is None or a.end_date >= first)]
    parties = {p.id: p.name for p in PartyRepository(db).list()}

    buffer = io.BytesIO()
    missing: list[str] = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("daily-hours.csv", _csv(
            ["Date", "Day", "Week starting (Sunday)", "Hours", "Assignment", "Type", "Note", "Status",
             "Submission ID"],
            _daily_rows(entries, by_id, clients)))
        zf.writestr("assignments.csv", _csv(
            ["Client", "Engagement type", "Pay-to party", "Start", "End"], _assignment_rows(touching, parties)))
        zf.writestr("submissions.csv", _csv(
            ["Submission ID", "Week starting (Sunday)", "First day", "Last day", "Days worked", "Total hours",
             "Regular hours", "Overtime hours", "Hourly rate", "Overtime rate", "Regular pay", "Overtime pay",
             "Total pay", "Status", "Submitted at", "Decided at", "Admin comment", "Attachments"],
            _submission_rows(subs)))
        for s in subs:
            folder = f"attachments/{s.week_start.isoformat()}_submission-{s.id}"
            for n, a in enumerate(s.attachments, start=1):
                name = f"{n:02d}_{_safe_filename(a.original_filename, f'attachment{Path(a.image_path).suffix}')}"
                if storage.image_exists(a.image_path):
                    zf.writestr(f"{folder}/{name}", storage.read_image(a.image_path))
                else:
                    missing.append(f"{folder}/{name}")
        zf.writestr("README.txt", "\r\n".join([
            f"Timesheets for {user.full_name or user.email} ({user.email})",
            f"Period: {first.isoformat()} to {last.isoformat()}",
            f"Generated: {_when(datetime.now(timezone.utc))}",
            "",
            f"daily-hours.csv  {len(entries)} entr{'y' if len(entries) == 1 else 'ies'} logged in the period, "
            "with client, type, notes and status.",
            f"assignments.csv  {len(touching)} assignment(s) in the period: client, engagement type, pay-to party.",
            f"submissions.csv  {len(subs)} submission(s) covering days in the period. Hours and pay are",
            "                 as submitted; a submission may include days just outside the period.",
            "attachments/     the files attached to each submission (screenshots, PDFs, Word documents).",
            *(["", "Attached files that could not be found on the server:", *missing] if missing else []),
        ]))

    name = f"timesheets_{_slug(user.full_name or user.email.split('@')[0])}_{first.isoformat()}_to_{last.isoformat()}.zip"
    return Export(filename=name, content=buffer.getvalue())
