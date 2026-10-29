"""The dry run (Phase 2 brief §5): what a policy change would do to open items, before it is saved.

An open item is an assignment's billing period that ended in the last OPEN_ITEM_DAYS days and has
approved hours. An item's hours are the approved entries linked to the assignment, plus the
person's not-assigned entries within the assignment's dates (e.g. days logged before entries had a
client). Entries marked internal never count.
Billing overtime is per assignment: only the assignment's own hours count toward it. When an item
has unlinked hours and the person has an overlapping assignment, those hours could belong to
either, so the item is marked approximate and left out of every total.

An entry's billable override (set by an admin) wins over policy: false leaves it out of billing,
true bills a holiday or time-off entry even when policy doesn't.

Each item is evaluated as of the later of today and the change's start date ("Due date if invoiced
on <date>"), with the rules as they are and with the change. Only dates and billable hours are
compared: amounts need bill rates, which come in Phase 3. Nothing here writes to the database.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.models import Assignment, EntryType, Party, PolicyScope, PolicyVersion, TimeEntry, User
from app.money import week_start_sunday
from app.policy.engine import (
    Entry, HoursTotals, aging_status, billable_lines, payment_due_date, split_hours, submission_deadline, totals,
)
from app.policy.periods import Period, periods_between
from app.policy.resolve import ResolvedPolicy, levels_for_assignment, resolve_levels, scope_key
from app.repositories.parties import AssignmentRepository
from app.repositories.policies import PolicyRepository
from app.repositories.timesheets import TimesheetRepository
from app.schemas import BillableHoursOut, PolicyItemChange, PolicyOpenItemOut, PolicyPeriodChangeOut

OPEN_ITEM_DAYS = 120
MAX_LISTED = 200
APPROXIMATE_NOTE = ("Approximate: some hours have no client yet and the person is on overlapping assignments, so "
                    "they can't be split between clients. Those items are marked and left out of the totals. "
                    "Assign the hours under Billing › Clients and assignments.")
_LONGEST_PERIOD = 31  # days: periods that ended in the window started at most this long before it
_BIG = 10_000         # impact of a date appearing or disappearing (e.g. "no deadline" → a date)
_KINDS = ("regular", "overtime", "holiday", "time_off")
_HOUR_LABELS = {"regular": "Billable regular hours", "overtime": "Billable overtime hours",
                "holiday": "Billable holiday hours", "time_off": "Billable time-off hours"}


def long_date(d: date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


@dataclass
class _Facts:
    """One open item under one set of rules."""
    period: Period             # the billing period
    start: date                # the item: the period within the assignment's dates
    end: date
    deadline: date | None
    voids: bool
    due: str                   # YYYY-MM-DD, or "Net N from receipt"
    aging: int | None
    billable: dict[str, int] = field(default_factory=dict)


@dataclass
class DryRun:
    open_items: int
    affected_items: int
    approximate_items: int
    items: list[PolicyOpenItemOut]
    period_changes: list[PolicyPeriodChangeOut]
    hours_before: BillableHoursOut
    hours_after: BillableHoursOut
    notes: list[str]


def _reached(rows: list[tuple[Assignment, User, Party]], scope: str, scope_id: int | None):
    if scope == PolicyScope.PARTY:
        return [r for r in rows if r[0].party_id == scope_id]
    if scope == PolicyScope.ASSIGNMENT:
        return [r for r in rows if r[0].id == scope_id]
    return rows


def feeding_keys(db: Session, scope: str, scope_id: int | None) -> list[str]:
    """Every level whose versions feed a preview of a change at this scope: the company, the scope
    itself, and the client and assignment levels of every assignment the change reaches."""
    keys = {scope_key(PolicyScope.COMPANY), scope_key(scope, scope_id)}
    for a, _, _ in _reached(AssignmentRepository(db).list_with_names(), scope, scope_id):
        keys |= {key for _, key in levels_for_assignment(a.party_id, a.id)}
    return sorted(keys)


def _rough(a: Assignment, others: list[Assignment], entries: list[TimeEntry], start: date, end: date) -> bool:
    """Approximate: the item has unlinked hours and another assignment of the person overlaps it."""
    unlinked = any(e.assignment_id is None and e.minutes > 0 and start <= e.work_date <= end
                   for e in _mine(a, entries))
    return unlinked and any(o.id != a.id and o.start_date <= end and (o.end_date is None or o.end_date >= start)
                            for o in others)


def _mine(a: Assignment, entries: list[TimeEntry]) -> list[TimeEntry]:
    """The assignment's entries: linked to it, or not assigned (and not internal) within its dates."""
    return [e for e in entries if e.assignment_id == a.id or (
        e.assignment_id is None and not e.internal and e.work_date >= a.start_date and (a.end_date is None or e.work_date <= a.end_date))]


def _billable_override_minutes(entries: list[TimeEntry], kind: str, start: date, end: date) -> int:
    """Minutes of `kind` an admin marked billable within start..end."""
    return sum(e.minutes for e in entries
               if e.entry_type == kind and e.billable_override is True and start <= e.work_date <= end)


def _facts(a: Assignment, policy: ResolvedPolicy, entries: list[TimeEntry], today: date, on: date) -> dict:
    """{(start, end): _Facts} for the assignment's open items under `policy`."""
    frequency, anchor = policy.get("invoice_frequency"), policy.get("period_anchor_date")
    first, last = today - timedelta(days=OPEN_ITEM_DAYS), today - timedelta(days=1)
    # Overridden to not billable: out of billing altogether, overtime included.
    mine = [e for e in _mine(a, entries) if e.billable_override is not False]
    by_week: dict[date, list[Entry]] = defaultdict(list)
    for e in mine:
        if e.entry_type == EntryType.WORK or e.billable_override is not True:
            by_week[week_start_sunday(e.work_date)].append(Entry(e.work_date, e.minutes, e.entry_type))
    splits = {week: split_hours(week_entries, policy) for week, week_entries in by_week.items()}

    due = payment_due_date(on, None, policy)
    due_text = due.isoformat() if due else f"Net {policy.get('payment_terms_days')} from receipt"
    out: dict[tuple[date, date], _Facts] = {}
    for period in periods_between(first, last, frequency, anchor):
        if not first <= period.end <= last:
            continue
        start, end = max(period.start, a.start_date), min(period.end, a.end_date or period.end)
        if start > end:
            continue
        hours = HoursTotals()
        week = week_start_sunday(start)
        while week <= end:
            part = totals(splits.get(week, []), start, end)
            hours = HoursTotals(*(getattr(hours, f"{k}_minutes") + getattr(part, f"{k}_minutes") for k in _KINDS))
            week += timedelta(days=7)
        forced = {k: _billable_override_minutes(mine, k, start, end) for k in (EntryType.HOLIDAY, EntryType.TIME_OFF)}
        if hours.total_minutes + sum(forced.values()) == 0:
            continue  # no approved hours: not an open item
        deadline = submission_deadline(period.end, policy)
        billable = {k: 0 for k in _KINDS}
        for line in billable_lines(hours, 0, policy):
            billable[line.kind] = line.minutes
        for k, minutes in forced.items():  # billable whatever the policy says
            billable[k] += minutes
        out[(start, end)] = _Facts(period=period, start=start, end=end, deadline=deadline,
                                   voids=deadline is not None and policy.get("missed_window_effect") == "void",
                                   due=due_text, aging=aging_status(period.end, today, policy), billable=billable)
    return out


def _date_gap(before: str | date | None, after: str | date | None) -> int:
    def as_date(v: str | date | None) -> date | None:
        if isinstance(v, date) or v is None:
            return v
        try:
            return date.fromisoformat(v)
        except ValueError:
            return None  # "Net N from receipt"
    b, a = as_date(before), as_date(after)
    if before == after:
        return 0
    return abs((a - b).days) if a is not None and b is not None else _BIG


def _diff(b: _Facts, a: _Facts, due_label: str) -> tuple[list[PolicyItemChange], tuple[int, int]]:
    """(the facts that change, (largest date change in days, largest hours change in minutes))."""
    changes: list[PolicyItemChange] = []
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    if b.deadline != a.deadline:
        changes.append(PolicyItemChange(field="deadline", label="Submission deadline", kind="date",
                                        before=iso(b.deadline), after=iso(a.deadline)))
    if b.voids != a.voids:
        changes.append(PolicyItemChange(field="voids", label="Void if the deadline is missed", kind="bool",
                                        before=b.voids, after=a.voids))
    if b.due != a.due:
        changes.append(PolicyItemChange(field="due", label=due_label, kind="due", before=b.due, after=a.due))
    if b.aging != a.aging:
        changes.append(PolicyItemChange(field="aging", label="Aging alert", kind="days", before=b.aging, after=a.aging))
    for k in _KINDS:
        if b.billable[k] != a.billable[k]:
            changes.append(PolicyItemChange(field=k, label=_HOUR_LABELS[k], kind="minutes",
                                            before=b.billable[k], after=a.billable[k]))
    days = max(_date_gap(b.deadline, a.deadline), _date_gap(b.due, a.due), 0)
    minutes = max((abs(b.billable[k] - a.billable[k]) for k in _KINDS), default=0)
    return changes, (days, minutes)


def _hours(facts: list[_Facts]) -> BillableHoursOut:
    return BillableHoursOut(**{f"{k}_minutes": sum(f.billable[k] for f in facts) for k in _KINDS})


def run(db: Session, scope: str, scope_id: int | None, pretend: PolicyVersion, today: date) -> DryRun:
    """The effect of saving `pretend` (unsaved) on the open items it reaches."""
    on = max(today, pretend.effective_from)
    due_label = f"Due date if invoiced on {long_date(on)}"
    rows = AssignmentRepository(db).list_with_names()
    by_user: dict[int, list[Assignment]] = defaultdict(list)
    for a, _, _ in rows:
        by_user[a.user_id].append(a)
    reached = _reached(rows, scope, scope_id)

    keys = {scope_key(PolicyScope.COMPANY)} | {k for a, _, _ in reached for _, k in levels_for_assignment(a.party_id, a.id)}
    versions = PolicyRepository(db).for_scopes(sorted(keys))
    first = week_start_sunday(today - timedelta(days=OPEN_ITEM_DAYS + _LONGEST_PERIOD))
    entries: dict[int, list[TimeEntry]] = defaultdict(list)
    for e in TimesheetRepository(db).approved_between(sorted({a.user_id for a, _, _ in reached}), first, today):
        entries[e.user_id].append(e)

    changed: list[tuple[tuple[int, int], PolicyOpenItemOut]] = []
    period_changes: list[PolicyPeriodChangeOut] = []
    counted_before: list[_Facts] = []
    counted_after: list[_Facts] = []
    open_items = approximate = 0
    for a, user, party in reached:
        levels = levels_for_assignment(a.party_id, a.id)
        before = _facts(a, resolve_levels(levels, versions, on), entries[a.user_id], today, on)
        after = _facts(a, resolve_levels(levels, versions, on, pretend), entries[a.user_id], today, on)
        person = user.full_name or user.email
        open_items += len(after)
        rough = {k: _rough(a, by_user[a.user_id], entries[a.user_id], *k) for k in set(before) | set(after)}
        approximate += sum(rough[k] for k in after)
        counted_before += [f for k, f in before.items() if not rough[k]]
        counted_after += [f for k, f in after.items() if not rough[k]]
        if set(before) != set(after):
            fmt = lambda facts: [f"{s.isoformat()}..{e.isoformat()}" for s, e in sorted(facts)]  # noqa: E731
            period_changes.append(PolicyPeriodChangeOut(
                assignment_id=a.id, person=person, client=party.name, approximate=any(rough.values()),
                before=fmt(before), after=fmt(after)))
        for k in sorted(set(before) & set(after)):
            changes, impact = _diff(before[k], after[k], due_label)
            if changes:
                changed.append((impact, PolicyOpenItemOut(
                    assignment_id=a.id, person=person, client=party.name, period_start=k[0], period_end=k[1],
                    approximate=rough[k], changes=changes)))

    changed.sort(key=lambda row: (-row[0][0], -row[0][1], row[1].period_start, row[1].person, row[1].assignment_id))
    notes = [APPROXIMATE_NOTE] if approximate or any(i.approximate for _, i in changed) else []
    if pretend.effective_from > today:
        notes.append(f"The change starts on {long_date(pretend.effective_from)}: items are shown as if invoiced that day.")
    return DryRun(
        open_items=open_items, affected_items=len(changed), approximate_items=approximate,
        items=[item for _, item in changed[:MAX_LISTED]], period_changes=period_changes[:MAX_LISTED],
        hours_before=_hours(counted_before), hours_after=_hours(counted_after), notes=notes,
    )
