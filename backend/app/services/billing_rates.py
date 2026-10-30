"""Bill rates (Phase 3 Step 2): what a client is billed per hour on an assignment, from a date.

Rates are dated rows that are never edited (migration 0022). The rate on a day is the row with the
latest effective_from on or before it; a correction is a new row on the same date, and the later
row wins. Later invoice steps read rates through `rate_on`.

The spread shown to admins is the bill rate minus the employee's approved hourly pay rate, before
employer costs. It is computed when shown, never stored, and pay never reads bill rates (D-18).
For C2C the employee's pay rate doesn't apply (the sub-vendor is paid), and the sub-vendor rate
isn't recorded yet, so there is no spread to show.
"""
from datetime import date

from app.models import Assignment, AssignmentBillRate, EngagementType, User


def rate_on(rows: list[AssignmentBillRate], day: date) -> AssignmentBillRate | None:
    """The row in force on `day`: latest effective_from on or before it; on the same date, the
    later row (a correction). `rows` in the order they were added."""
    dated = [(r.effective_from, n, r) for n, r in enumerate(rows) if r.effective_from <= day]
    return max(dated, key=lambda t: (t[0], t[1]))[2] if dated else None


def replaced(rows: list[AssignmentBillRate]) -> dict[int, int]:
    """{row id: the id of the earlier same-date row it replaces}."""
    latest: dict[date, int] = {}
    out: dict[int, int] = {}
    for r in rows:
        if r.effective_from in latest:
            out[r.id] = latest[r.effective_from]
        latest[r.effective_from] = r.id
    return out


def spread(assignment: Assignment, bill_rate_cents: int | None, employee: User) -> tuple[int | None, str]:
    """(spread in cents per hour, status). Status: ok, c2c, no_bill_rate or no_pay_rate."""
    if assignment.engagement_type == EngagementType.C2C:
        return None, "c2c"
    if bill_rate_cents is None:
        return None, "no_bill_rate"
    if employee.hourly_rate_cents is None:
        return None, "no_pay_rate"
    return bill_rate_cents - employee.hourly_rate_cents, "ok"
