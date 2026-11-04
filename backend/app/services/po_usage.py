"""How much of a PO's cap is used, and what lies beyond it (Phase 3 Step 4). Computed on read, never
stored, so an amendment that raises the cap releases hours at once.

One cap per PO, shared by every linked assignment, used up in date order (same day: by assignment,
then regular, overtime, holiday, time off) from the approved billable pieces (services/
billing_hours.py) within the PO's dates. A day that only partly fits is split. Amount caps count
labour only, at the amounts invoices will use; with a "both" cap a piece must fit both. What
doesn't fit is "over": held for an amendment (overrun_behavior = hold_for_amendment) or blocked
(block). Neither ever stops the internal approval of a timesheet for pay; both keep the hours off
client confirmation and invoices until the PO is amended (Steps 5 and 7).
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from app.policy.engine import line_amount
from app.services.billing_hours import Piece


@dataclass
class Tally:
    used_minutes: int = 0
    used_cents: int = 0
    over_minutes: int = 0
    over_cents: int = 0


@dataclass
class Usage:
    total: Tally = field(default_factory=Tally)
    by_assignment: dict[int, Tally] = field(default_factory=lambda: defaultdict(Tally))
    # (day, assignment id) → minutes and cents beyond the cap
    over_days: dict[tuple[date, int], Tally] = field(default_factory=lambda: defaultdict(Tally))
    unpriced_minutes: int = 0  # hours on days with no bill rate: they count, their amount is unknown
    fitted: list[tuple[Piece, int]] = field(default_factory=list)  # each piece, in order, with the minutes inside the cap


def _fit(minutes: int, rate: Decimal | None, left_minutes: int | None, left_cents: int | None) -> int:
    """How many of `minutes` fit in what is left of the cap."""
    fit = minutes if left_minutes is None else min(minutes, left_minutes)
    if left_cents is not None and rate:
        fit = min(fit, int(Decimal(left_cents) * 60 / rate))
        while fit > 0 and line_amount(fit, rate) > left_cents:
            fit -= 1
    return max(fit, 0)


def consume(pieces: list[Piece], cap_minutes: int | None, cap_cents: int | None) -> Usage:
    """Use up the cap with `pieces` in the order given (billing_hours sorts them by date)."""
    usage = Usage()
    left_minutes, left_cents = cap_minutes, cap_cents
    for p in pieces:
        amount = line_amount(p.minutes, p.rate) if p.rate is not None else 0
        if p.rate is None:
            usage.unpriced_minutes += p.minutes
        fit = _fit(p.minutes, p.rate, left_minutes, left_cents)
        fit_cents = line_amount(fit, p.rate) if p.rate is not None else 0
        if left_minutes is not None:
            left_minutes -= fit
        if left_cents is not None:
            left_cents -= fit_cents
        usage.fitted.append((p, fit))
        for tally in (usage.total, usage.by_assignment[p.assignment_id]):
            tally.used_minutes += fit
            tally.used_cents += fit_cents
            tally.over_minutes += p.minutes - fit
            tally.over_cents += amount - fit_cents
        if fit < p.minutes:
            over = usage.over_days[(p.work_date, p.assignment_id)]
            over.over_minutes += p.minutes - fit
            over.over_cents += amount - fit_cents
    return usage
