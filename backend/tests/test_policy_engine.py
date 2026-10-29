"""The policy engine and billing periods (Phase 2, P2-04): every worked example of the Phase 2 brief
(§8) that is a date or amount. Pure functions: no database or app needed."""
from datetime import date, timedelta

import pytest

from app.policy.engine import (
    Entry, HoursTotals, aging_status, billable_lines, can_raise_invoice, check_invoice_hours, earliest_invoice_date,
    invoice_date_problem, payment_due_date, split_hours, submission_deadline, threshold_minutes, totals,
)
from app.policy.fields import clean, defaults
from app.policy.periods import Period, period_containing, periods_between
from app.policy.resolve import ResolvedPolicy

H = 60
OCT_END = date(2026, 10, 31)


def policy(level: str = "party", **values) -> ResolvedPolicy:
    """The platform defaults with `values` set (validated as at `level`)."""
    return ResolvedPolicy(as_of=OCT_END, values={**defaults(), **clean(values, level)}, sources={})


def week(start: date, *days: tuple[int, float, str] | tuple[int, float]) -> list[Entry]:
    """(day offset from `start`, hours[, type]) → entries."""
    return [Entry(start + timedelta(days=d[0]), int(d[1] * H), *d[2:]) for d in days]


# ---------------------------------------------------------------- dates
def test_octobers_invoice_dated_nov_1_net_30_is_due_dec_1() -> None:
    assert earliest_invoice_date(OCT_END) == date(2026, 11, 1)
    assert payment_due_date(date(2026, 11, 1), None, policy(payment_terms_days=30)) == date(2026, 12, 1)


def test_net_45_from_receipt() -> None:
    p = policy(payment_terms_days=45, terms_counted_from="receipt_date")
    assert payment_due_date(date(2026, 11, 1), date(2026, 11, 3), p) == date(2026, 12, 18)
    assert payment_due_date(date(2026, 11, 1), None, p) is None  # waits for the receipt date


def test_submission_deadline() -> None:
    assert submission_deadline(OCT_END, policy(submission_window_days=45)) == date(2026, 12, 15)
    assert submission_deadline(OCT_END, policy()) is None  # no window: no deadline


def test_aging_returns_the_highest_threshold_reached() -> None:
    p = policy()  # default thresholds 30, 60, 90
    assert [aging_status(OCT_END, date.fromisoformat(d), p) for d in (
        "2026-11-29", "2026-11-30", "2026-12-29", "2026-12-30", "2027-01-28", "2027-01-29", "2027-06-01")] == \
        [None, 30, 30, 60, 60, 90, 90]
    custom = policy("company", unbilled_aging_alert_days=[45, 15])
    assert aging_status(OCT_END, date(2026, 11, 20), custom) == 15


def test_an_invoice_only_after_its_period_ends_and_dated_today() -> None:
    assert not can_raise_invoice(OCT_END, date(2026, 10, 31))
    assert can_raise_invoice(OCT_END, date(2026, 11, 1))
    assert invoice_date_problem(date(2026, 10, 31), OCT_END, today=date(2026, 10, 31)) == "period_not_ended"
    assert invoice_date_problem(date(2026, 11, 1), OCT_END, today=date(2026, 11, 1)) is None
    assert invoice_date_problem(date(2026, 11, 1), OCT_END, today=date(2026, 11, 2)) == "not_today"  # backdated
    assert invoice_date_problem(date(2026, 11, 3), OCT_END, today=date(2026, 11, 2)) == "not_today"  # future


# ---------------------------------------------------------------- hours
def test_fifty_hour_week_at_40_dollars() -> None:
    """Threshold 40, multiplier 1.5: $1,600 regular + $600 overtime = $2,200."""
    days = split_hours(week(date(2026, 10, 4), *((d, 10) for d in range(1, 6))), policy())
    hours = totals(days)
    assert (hours.regular_minutes, hours.overtime_minutes) == (40 * H, 10 * H)
    lines = billable_lines(hours, 4000, policy())
    assert [(line.kind, line.amount_cents) for line in lines] == [("regular", 160_000), ("overtime", 60_000)]
    assert sum(line.amount_cents for line in lines) == 220_000


def test_overtime_not_billable() -> None:
    hours = totals(split_hours(week(date(2026, 10, 4), *((d, 10) for d in range(1, 6))), policy()))
    lines = billable_lines(hours, 4000, policy(overtime_billable=False))
    assert [(line.kind, line.amount_cents) for line in lines] == [("regular", 160_000)]


def test_holidays_and_time_off_never_count_toward_overtime() -> None:
    days = split_hours(week(date(2026, 10, 4), (1, 8, "holiday"), (2, 10), (3, 10), (4, 10), (5, 10),
                            (6, 8, "time_off")), policy())
    hours = totals(days)
    assert hours == HoursTotals(regular_minutes=40 * H, overtime_minutes=0, holiday_minutes=8 * H, time_off_minutes=8 * H)
    # billed only when the client pays for them, at the regular rate
    assert [line.kind for line in billable_lines(hours, 4000, policy())] == ["regular"]
    lines = billable_lines(hours, 4000, policy(holidays_billable=True, time_off_billable=True))
    assert [(line.kind, line.amount_cents) for line in lines] == [
        ("regular", 160_000), ("holiday", 32_000), ("time_off", 32_000)]


def test_overtime_lands_on_the_days_it_is_earned_across_a_period_end() -> None:
    """Week Sun Nov 29 – Sat Dec 5, 2026: 10 h a day Mon–Fri. Overtime is earned on Friday Dec 4, so
    November's invoice gets 10 h regular and December's 30 h regular + 10 h overtime."""
    days = split_hours(week(date(2026, 11, 29), *((d, 10) for d in range(1, 6))), policy())
    november, december = Period(date(2026, 11, 1), date(2026, 11, 30)), Period(date(2026, 12, 1), date(2026, 12, 31))
    assert totals(days, november.start, november.end) == HoursTotals(regular_minutes=10 * H)
    assert totals(days, december.start, december.end) == HoursTotals(regular_minutes=30 * H, overtime_minutes=10 * H)
    # and the other way round: Sep 27 – Oct 3, 12 h a day Mon–Thu, overtime on Thursday Oct 1
    days = split_hours(week(date(2026, 9, 27), *((d, 12) for d in range(1, 5))), policy())
    assert totals(days, end=date(2026, 9, 30)) == HoursTotals(regular_minutes=36 * H)
    assert totals(days, start=date(2026, 10, 1)) == HoursTotals(regular_minutes=4 * H, overtime_minutes=8 * H)


def test_the_threshold_comes_from_policy_and_may_be_fractional() -> None:
    p = policy("company", overtime_weekly_threshold_hours="37.5")
    assert threshold_minutes(p) == 2250
    hours = totals(split_hours(week(date(2026, 10, 4), *((d, 8) for d in range(1, 6))), p))
    assert (hours.regular_minutes, hours.overtime_minutes) == (2250, 150)


def test_several_entries_on_one_day_and_one_week_only() -> None:
    days = split_hours(week(date(2026, 10, 4), (1, 4), (1, 4, "time_off"), (2, 38)), policy())
    assert [(d.work_date.day, d.regular_minutes, d.overtime_minutes, d.time_off_minutes) for d in days] == [
        (5, 4 * H, 0, 4 * H), (6, 36 * H, 2 * H, 0)]
    with pytest.raises(ValueError):
        split_hours([Entry(date(2026, 10, 3), H), Entry(date(2026, 10, 4), H)], policy())  # Sat and next Sun


# ---------------------------------------------------------------- money
def test_rounding_happens_once_per_line() -> None:
    """10 h 15 m at $33.33 with a 1.5 multiplier: the overtime rate is 4,999.5 cents an hour, kept exact;
    615 min × 4,999.5 / 60 = 51,244.875 cents → $512.45."""
    hours = HoursTotals(regular_minutes=615, overtime_minutes=615)
    regular, overtime = billable_lines(hours, 3333, policy())
    assert (regular.amount_cents, overtime.amount_cents) == (34_163, 51_245)  # 34,163.25 → 34,163
    assert str(overtime.rate_cents_per_hour) == "4999.5"


def test_half_a_cent_rounds_up() -> None:
    lines = billable_lines(HoursTotals(regular_minutes=1), 30, policy())  # 0.5 cents
    assert lines[0].amount_cents == 1


# ---------------------------------------------------------------- checks
def test_invoice_hours_must_equal_approved_hours() -> None:
    approved = HoursTotals(regular_minutes=160 * H, overtime_minutes=8 * H)
    assert check_invoice_hours(HoursTotals(regular_minutes=160 * H), approved) == "short_billing"
    assert check_invoice_hours(approved, HoursTotals(regular_minutes=160 * H)) == "over_billing"
    assert check_invoice_hours(HoursTotals(regular_minutes=168 * H), approved) == "split_mismatch"
    assert check_invoice_hours(approved, approved) == "ok"


# ---------------------------------------------------------------- periods
@pytest.mark.parametrize("day, frequency, anchor, expected", [
    ("2026-10-28", "weekly", None, ("2026-10-25", "2026-10-31")),         # Sun → Sat
    ("2026-10-25", "weekly", None, ("2026-10-25", "2026-10-31")),
    ("2026-10-15", "semi_monthly", None, ("2026-10-01", "2026-10-15")),
    ("2026-10-16", "semi_monthly", None, ("2026-10-16", "2026-10-31")),
    ("2028-02-20", "semi_monthly", None, ("2028-02-16", "2028-02-29")),   # leap year
    ("2026-02-03", "monthly", None, ("2026-02-01", "2026-02-28")),
    ("2026-10-28", "biweekly", "2026-10-04", ("2026-10-18", "2026-10-31")),
    ("2026-10-03", "biweekly", "2026-10-04", ("2026-09-20", "2026-10-03")),  # before the anchor
    ("2026-10-04", "biweekly", "2026-10-04", ("2026-10-04", "2026-10-17")),
])
def test_billing_periods(day: str, frequency: str, anchor: str | None, expected: tuple[str, str]) -> None:
    period = period_containing(date.fromisoformat(day), frequency, date.fromisoformat(anchor) if anchor else None)
    assert (period.start.isoformat(), period.end.isoformat()) == expected


def test_periods_between_cover_the_range_without_gaps() -> None:
    got = list(periods_between(date(2026, 10, 10), date(2026, 11, 20), "semi_monthly"))
    assert [(p.start.isoformat(), p.end.isoformat()) for p in got] == [
        ("2026-10-01", "2026-10-15"), ("2026-10-16", "2026-10-31"), ("2026-11-01", "2026-11-15"),
        ("2026-11-16", "2026-11-30")]
    with pytest.raises(ValueError):
        period_containing(date(2026, 10, 1), "biweekly")  # no anchor
