"""Billable hours and amounts per assignment and day, from approved time (Phase 3 Step 4). PO usage
reads them now; invoices (Step 7) build on the same pieces.

Which time counts: entries linked to the assignment in approved timesheets (from Step 5, the
client-confirmed ones where require_client_approval). An admin's billable override of false takes
an entry out entirely; true makes a holiday or time off billable whatever the policy says.

Billing overtime is per assignment (Phase 3 brief, Step 1): earned in date order within the
Sunday→Saturday week, counting that assignment's work entries only, and belonging to the day it is
earned on. A week's rules are the assignment's policy as of the week's Sunday. Each piece is priced
at the bill rate in force that day (overtime × the policy multiplier); it is left out when the
policy doesn't bill that kind (overtime, holidays, time off). A day with no bill rate gets
rate None: its hours count, its amount can't be known.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import EntryType, TimeEntry
from app.money import week_start_sunday
from app.policy.engine import Entry, LineKind, split_hours
from app.policy.resolve import resolve_policy
from app.repositories.parties import AssignmentRepository
from app.repositories.timesheets import TimesheetRepository
from app.services import billing_rates

KIND_ORDER: tuple[LineKind, ...] = ("regular", "overtime", "holiday", "time_off")


@dataclass(frozen=True)
class Piece:
    """Billable minutes of one kind, on one day, for one assignment."""
    assignment_id: int
    work_date: date
    kind: LineKind
    minutes: int
    rate: Decimal | None  # cents per hour for this kind; None = no bill rate that day


def _week_pieces(assignment_id: int, entries: list[TimeEntry], policy, rates) -> list[Piece]:
    """One assignment's pieces for one week (`entries` all in that week)."""
    split_in = [Entry(e.work_date, e.minutes, e.entry_type) for e in entries
                if e.entry_type == EntryType.WORK or e.billable_override is not True]
    forced: dict[tuple[date, str], int] = defaultdict(int)
    for e in entries:
        if e.entry_type != EntryType.WORK and e.billable_override is True:
            forced[(e.work_date, e.entry_type)] += e.minutes
    billed = {"regular": True, "overtime": bool(policy.get("overtime_billable")),
              "holiday": bool(policy.get("holidays_billable")), "time_off": bool(policy.get("time_off_billable"))}
    multiplier: Decimal = policy.get("overtime_multiplier")
    out: list[Piece] = []
    days = {d.work_date: d for d in split_hours(split_in, policy)}
    for day in sorted(set(days) | {d for d, _ in forced}):
        split = days.get(day)
        row = billing_rates.rate_on(rates, day)
        base = Decimal(row.rate_cents) if row else None
        minutes = {
            "regular": split.regular_minutes if split else 0,
            "overtime": split.overtime_minutes if split and billed["overtime"] else 0,
            "holiday": (split.holiday_minutes if split and billed["holiday"] else 0) + forced[(day, EntryType.HOLIDAY)],
            "time_off": (split.time_off_minutes if split and billed["time_off"] else 0) + forced[(day, EntryType.TIME_OFF)],
        }
        for kind in KIND_ORDER:
            if minutes[kind]:
                rate = None if base is None else base * multiplier if kind == "overtime" else base
                out.append(Piece(assignment_id, day, kind, minutes[kind], rate))
    return out


def approved_pieces(db: Session, assignment_ids: list[int], first: date, last: date,
                    also_submission_ids: tuple[int, ...] = ()) -> list[Piece]:
    """The billable pieces of these assignments within first..last, in date order (same day:
    by assignment, then regular, overtime, holiday, time off). `also_submission_ids` count as if
    approved (to show what approving a submission would do)."""
    if not assignment_ids or last < first:
        return []
    # From the Sunday of the first week, so overtime counts the whole week.
    entries = TimesheetRepository(db).approved_for_assignments(
        assignment_ids, week_start_sunday(first), last, also_submission_ids)
    rates = AssignmentRepository(db).bill_rates(assignment_ids)
    by_week: dict[tuple[int, date], list[TimeEntry]] = defaultdict(list)
    for e in entries:
        if e.billable_override is not False:
            by_week[(e.assignment_id, week_start_sunday(e.work_date))].append(e)
    pieces: list[Piece] = []
    for (assignment_id, week), week_entries in by_week.items():
        policy = resolve_policy(db, assignment_id=assignment_id, as_of=week)
        pieces += [p for p in _week_pieces(assignment_id, week_entries, policy, rates[assignment_id])
                   if first <= p.work_date <= last]
    return sorted(pieces, key=lambda p: (p.work_date, p.assignment_id, KIND_ORDER.index(p.kind)))

