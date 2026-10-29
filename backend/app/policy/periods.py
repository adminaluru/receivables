"""Billing periods (Phase 2 brief, "Billing periods"). Dates are calendar dates in the company's
time zone; callers pass dates already in it.

    weekly         Sunday → Saturday
    biweekly       14 days, counted from period_anchor_date (any day; periods run both ways from it)
    semi_monthly   the 1st → 15th, and the 16th → the month's last day
    monthly        the calendar month
"""
import calendar
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from app.money import week_start_sunday

FREQUENCIES = ("weekly", "biweekly", "semi_monthly", "monthly")


@dataclass(frozen=True)
class Period:
    start: date
    end: date  # inclusive

    def __contains__(self, day: date) -> bool:
        return self.start <= day <= self.end


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def period_containing(day: date, frequency: str, anchor: date | None = None) -> Period:
    """The billing period `day` falls in."""
    match frequency:
        case "weekly":
            start = week_start_sunday(day)
            return Period(start, start + timedelta(days=6))
        case "biweekly":
            if anchor is None:
                raise ValueError("biweekly periods need period_anchor_date")
            start = anchor + timedelta(days=14 * ((day - anchor).days // 14))  # floor: works before the anchor too
            return Period(start, start + timedelta(days=13))
        case "semi_monthly":
            if day.day <= 15:
                return Period(day.replace(day=1), day.replace(day=15))
            return Period(day.replace(day=16), _month_end(day))
        case "monthly":
            return Period(day.replace(day=1), _month_end(day))
    raise ValueError(f"unknown invoice frequency {frequency!r}")


def periods_between(first: date, last: date, frequency: str, anchor: date | None = None) -> Iterator[Period]:
    """Every period overlapping first..last (inclusive), in order."""
    day = first
    while day <= last:
        period = period_containing(day, frequency, anchor)
        yield period
        day = period.end + timedelta(days=1)
