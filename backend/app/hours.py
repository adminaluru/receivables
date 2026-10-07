"""Deterministic regular/overtime split for timesheets. Time is integer minutes — never floats."""
from dataclasses import dataclass


@dataclass(frozen=True)
class DaySplit:
    regular_minutes: int
    overtime_minutes: int


def split_week(minutes_per_day: list[int], daily_limit: int | None, weekly_limit: int) -> list[DaySplit]:
    """Split each day's worked minutes (week order, Sunday first) into regular and overtime.

    Rules:
      * weekly — once `weekly_limit` regular minutes are reached, every further minute is overtime
        (the US federal FLSA rule: over 40 hours in a workweek);
      * daily  — only if `daily_limit` is set: minutes beyond it in one day are also overtime.
    Days are walked in calendar order, so the weekly cap lands on the latest days worked.
    Example (40h weekly only): 8h on each of six days -> 40h regular + 8h overtime, all on day six.
    """
    splits: list[DaySplit] = []
    regular_so_far = 0
    for worked in minutes_per_day:
        day_cap = worked if daily_limit is None else min(worked, daily_limit)
        regular = min(day_cap, weekly_limit - regular_so_far)
        regular_so_far += regular
        splits.append(DaySplit(regular_minutes=regular, overtime_minutes=worked - regular))
    return splits


def split_totals(minutes_per_day: list[int], daily_limit: int | None, weekly_limit: int) -> tuple[int, int]:
    """(regular, overtime) totals for a set of days, using the same rules as `split_week`."""
    splits = split_week(minutes_per_day, daily_limit, weekly_limit)
    return sum(s.regular_minutes for s in splits), sum(s.overtime_minutes for s in splits)
