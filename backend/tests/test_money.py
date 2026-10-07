from datetime import date

import pytest

from app.money import allocate_total, pay_cents, to_cents, week_end_saturday, week_start_sunday


@pytest.mark.parametrize("day, expected", [
    (date(2026, 10, 4), date(2026, 10, 4)),   # Sunday -> itself
    (date(2026, 10, 6), date(2026, 10, 4)),   # Tuesday
    (date(2026, 10, 10), date(2026, 10, 4)),  # Saturday -> same week
    (date(2026, 10, 11), date(2026, 10, 11)), # next Sunday starts a new week
    (date(2027, 1, 1), date(2026, 12, 27)),   # week spanning New Year
])
def test_week_starts_on_sunday(day: date, expected: date) -> None:
    assert week_start_sunday(day) == expected
    assert week_end_saturday(expected).weekday() == 5  # Saturday


@pytest.mark.parametrize("minutes, rate, expected", [
    (60, 2500, 2500),     # 1h at $25
    (90, 2500, 3750),     # 1.5h
    (20, 1000, 333),      # 1/3 h at $10 = 333.33… → 333
    (30, 1001, 501),      # 500.5 → rounds half-up to 501
    (0, 9999, 0),
])
def test_pay_cents_is_exact(minutes: int, rate: int, expected: int) -> None:
    assert pay_cents(minutes, rate) == expected


def test_to_cents_avoids_float_drift() -> None:
    assert to_cents(0.1 + 0.2) == 30
    assert to_cents(2.675) == 268
    assert to_cents("19.99") == 1999


@pytest.mark.parametrize("items, total", [
    ([349, 299, 399], 1131),   # tax shared proportionally
    ([100, 100, 100], 100),    # discount larger than rounding
    ([1, 1, 1], 2),            # tiny amounts
    ([0, 0], 501),             # no weights -> even split
    ([5000], 5000),
])
def test_allocation_sums_exactly_to_total(items: list[int], total: int) -> None:
    out = allocate_total(items, total)
    assert sum(out) == total
    assert len(out) == len(items)
