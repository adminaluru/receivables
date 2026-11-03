"""The policy engine (Phase 2 brief §4): every billing date, limit and amount Phase 3 needs, computed
from a resolved policy. Pure functions: no database, no clock (the caller passes `today`).

Hours are integer minutes and money integer cents. Rates multiply exactly (Decimal) and each line is
rounded half-up once. Billing overtime here is weekly and policy-driven; pay overtime keeps today's
rules (app/hours.py, D-18) and is not computed here.

Fixed system rules (not configurable):
  * an invoice is raised only after its period ends: the earliest invoice date is period end + 1 day;
  * the invoice date is the day it is submitted: never in the future, never backdated;
  * invoice hours must equal approved hours exactly;
  * invoice numbers never repeat (allocation comes in Phase 3).
"""
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Protocol

from app.models import EntryType
from app.money import week_start_sunday


class Policy(Protocol):
    """A resolved policy (app.policy.resolve.ResolvedPolicy): typed values by field name."""
    def get(self, name: str) -> object: ...


# ---------------------------------------------------------------- dates
def earliest_invoice_date(period_end: date) -> date:
    return period_end + timedelta(days=1)


def can_raise_invoice(period_end: date, today: date) -> bool:
    """True from the day after the period ends."""
    return today >= earliest_invoice_date(period_end)


InvoiceDateProblem = Literal["period_not_ended", "not_today"]


def invoice_date_problem(invoice_date: date, period_end: date, today: date) -> InvoiceDateProblem | None:
    """Why an invoice date breaks the fixed rules, or None. The invoice date is the submission
    date (today, never future or backdated) and comes after the period ends."""
    if invoice_date != today:
        return "not_today"
    if not can_raise_invoice(period_end, invoice_date):
        return "period_not_ended"
    return None


def payment_due_date(invoice_date: date, receipt_date: date | None, policy: Policy) -> date | None:
    """Net terms from the invoice date, or from the day the client received the invoice. None while
    receipt-based terms wait for the receipt date (the invoice shows "Net N from receipt")."""
    days = timedelta(days=int(policy.get("payment_terms_days")))
    if policy.get("terms_counted_from") == "receipt_date":
        return None if receipt_date is None else receipt_date + days
    return invoice_date + days


def submission_deadline(period_end: date, policy: Policy) -> date | None:
    """The last day to submit the period's invoice, or None when the client has no window."""
    window = policy.get("submission_window_days")
    return None if window is None else period_end + timedelta(days=int(window))


def aging_status(period_end: date, today: date, policy: Policy) -> int | None:
    """The highest aging alert threshold (days after the period end) already reached, or None."""
    age = (today - period_end).days
    reached = [t for t in policy.get("unbilled_aging_alert_days") if age >= t]
    return max(reached) if reached else None


# ---------------------------------------------------------------- hours
@dataclass(frozen=True)
class Entry:
    work_date: date
    minutes: int
    entry_type: str = EntryType.WORK


@dataclass(frozen=True)
class DaySplit:
    work_date: date
    regular_minutes: int   # work hours within the weekly threshold
    overtime_minutes: int  # work hours beyond it
    holiday_minutes: int
    time_off_minutes: int


@dataclass(frozen=True)
class HoursTotals:
    regular_minutes: int = 0
    overtime_minutes: int = 0
    holiday_minutes: int = 0
    time_off_minutes: int = 0

    @property
    def total_minutes(self) -> int:
        return self.regular_minutes + self.overtime_minutes + self.holiday_minutes + self.time_off_minutes


def threshold_minutes(policy: Policy) -> int:
    hours: Decimal = policy.get("overtime_weekly_threshold_hours")
    return int(hours * 60)  # the registry only accepts whole minutes


def split_hours(week_entries: Iterable[Entry], policy: Policy) -> list[DaySplit]:
    """Regular and overtime minutes of ONE Sunday→Saturday week, per day.

    Only work hours count toward overtime; holidays and time off never do. Overtime is earned in
    date order and belongs to the day it is earned on, so a week that crosses a period end splits
    correctly: total the days inside each period (`totals`). Several entries on one day are allowed."""
    entries = sorted(week_entries, key=lambda e: e.work_date)  # stable: same-day entries keep their order
    if entries and len({week_start_sunday(e.work_date) for e in entries}) > 1:
        raise ValueError("split_hours takes the entries of one Sunday→Saturday week")
    limit = threshold_minutes(policy)
    worked = 0
    days: dict[date, list[int]] = {}
    for e in entries:
        if e.minutes < 0:
            raise ValueError("minutes can't be negative")
        regular = overtime = holiday = time_off = 0
        if e.entry_type == EntryType.WORK:
            regular = max(0, min(e.minutes, limit - worked))
            overtime = e.minutes - regular
            worked += e.minutes
        elif e.entry_type == EntryType.HOLIDAY:
            holiday = e.minutes
        elif e.entry_type == EntryType.TIME_OFF:
            time_off = e.minutes
        else:
            raise ValueError(f"unknown entry type {e.entry_type!r}")
        day = days.setdefault(e.work_date, [0, 0, 0, 0])
        for i, m in enumerate((regular, overtime, holiday, time_off)):
            day[i] += m
    return [DaySplit(d, *mins) for d, mins in days.items()]


def totals(days: Iterable[DaySplit], start: date | None = None, end: date | None = None) -> HoursTotals:
    """Sum of the days within start..end (inclusive; None = open)."""
    picked = [d for d in days if (start is None or d.work_date >= start) and (end is None or d.work_date <= end)]
    return HoursTotals(*(sum(getattr(d, f) for d in picked) for f in
                         ("regular_minutes", "overtime_minutes", "holiday_minutes", "time_off_minutes")))


# ---------------------------------------------------------------- money
LineKind = Literal["regular", "overtime", "holiday", "time_off"]


@dataclass(frozen=True)
class InvoiceLine:
    kind: LineKind
    minutes: int
    rate_cents_per_hour: Decimal  # exact; the overtime rate may have fractions of a cent
    amount_cents: int


def line_amount(minutes: int, rate_cents_per_hour: Decimal) -> int:
    """minutes × rate, exactly, rounded half-up once."""
    exact = Decimal(minutes) * rate_cents_per_hour / Decimal(60)
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def billable_lines(hours: HoursTotals, rate_cents_per_hour: int, policy: Policy) -> list[InvoiceLine]:
    """Invoice lines for the hours: regular and overtime separately, plus holidays and time off
    when the client pays for them (at the regular rate). Overtime is billed at rate × multiplier
    only when it is billable; an explicit overtime rate from the PO comes in Phase 3. Lines with no
    minutes are left out."""
    rate = Decimal(rate_cents_per_hour)
    candidates: list[tuple[LineKind, int, Decimal, bool]] = [
        ("regular", hours.regular_minutes, rate, True),
        ("overtime", hours.overtime_minutes, rate * policy.get("overtime_multiplier"), bool(policy.get("overtime_billable"))),
        ("holiday", hours.holiday_minutes, rate, bool(policy.get("holidays_billable"))),
        ("time_off", hours.time_off_minutes, rate, bool(policy.get("time_off_billable"))),
    ]
    return [InvoiceLine(kind, minutes, line_rate, line_amount(minutes, line_rate))
            for kind, minutes, line_rate, billable in candidates if billable and minutes > 0]


# ---------------------------------------------------------------- expenses
def billable_expense_cents(items: Iterable[tuple[str, int]], policy: Policy) -> int:
    """The part of a receipt the client pays for, from its (category, allocated cents) items:
    everything when expenses_billable is "yes", the items in billable_expense_categories when
    "some", nothing when "no". Allocated cents already carry each item's share of tax and tip."""
    match policy.get("expenses_billable"):
        case "yes":
            return sum(cents for _, cents in items)
        case "some":
            categories = set(policy.get("billable_expense_categories") or [])
            return sum(cents for category, cents in items if category in categories)
    return 0


def expense_markup_cents(cost_cents: int, policy: Policy) -> int:
    """cost × expense_markup_pct / 100, rounded half-up once."""
    exact = Decimal(cost_cents) * Decimal(str(policy.get("expense_markup_pct"))) / Decimal(100)
    return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))


# ---------------------------------------------------------------- checks
HoursCheck = Literal["ok", "short_billing", "over_billing", "split_mismatch"]


def check_invoice_hours(invoice: HoursTotals, approved: HoursTotals) -> HoursCheck:
    """Invoice hours must equal approved hours exactly. The total decides short or over billing;
    the same total with a different split (regular / overtime / holiday / time off) is a mismatch."""
    if invoice.total_minutes < approved.total_minutes:
        return "short_billing"
    if invoice.total_minutes > approved.total_minutes:
        return "over_billing"
    return "ok" if invoice == approved else "split_mismatch"
