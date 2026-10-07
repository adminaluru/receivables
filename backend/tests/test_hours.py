import pytest

from app.hours import split_totals, split_week

H = 60
DAY, WEEK = 8 * H, 40 * H


def _split(hours: list[float]) -> tuple[list[int], list[int]]:
    out = split_week([int(h * H) for h in hours], DAY, WEEK)
    return [s.regular_minutes for s in out], [s.overtime_minutes for s in out]


def test_standard_week_has_no_overtime() -> None:
    reg, ot = _split([0, 8, 8, 8, 8, 8, 0])
    assert sum(reg) == WEEK and sum(ot) == 0


def test_daily_rule_long_day_is_overtime() -> None:
    reg, ot = _split([0, 10, 8, 8, 8, 8, 0])  # 42h
    assert reg[1] == 8 * H and ot[1] == 2 * H
    assert sum(reg) == WEEK and sum(ot) == 2 * H


def test_weekly_cap_sixth_day_is_overtime() -> None:
    reg, ot = _split([0, 8, 8, 8, 8, 8, 8])  # 48h, never over 8 in a day
    assert sum(reg) == WEEK and sum(ot) == 8 * H
    assert reg[6] == 0 and ot[6] == 8 * H


def test_both_rules_together() -> None:
    reg, ot = _split([0, 10, 10, 10, 10, 10, 0])  # 50h: 2h/day daily OT, regular stops at 40
    assert reg == [0, 8 * H, 8 * H, 8 * H, 8 * H, 8 * H, 0]
    assert sum(ot) == 10 * H


def test_weekly_cap_can_split_a_day() -> None:
    reg, ot = _split([6, 8, 8, 8, 8, 8, 0])  # cap reached partway through Friday
    assert reg[5] == 2 * H and ot[5] == 6 * H
    assert sum(reg) == WEEK


@pytest.mark.parametrize("hours", [[0] * 7, [24] * 7, [7.75, 0, 9.5, 0, 12, 3, 1]])
def test_every_minute_is_counted_exactly_once(hours: list[float]) -> None:
    reg, ot = _split(hours)
    assert sum(reg) + sum(ot) == sum(int(h * H) for h in hours)
    assert sum(reg) <= WEEK and all(r <= DAY for r in reg)


# ---- default policy: weekly rule only (FLSA / Texas) — no daily limit
def _weekly(hours: list[float]) -> tuple[list[int], list[int]]:
    out = split_week([int(h * H) for h in hours], None, WEEK)
    return [s.regular_minutes for s in out], [s.overtime_minutes for s in out]


def test_weekly_only_long_days_are_regular_until_40h() -> None:
    reg, ot = _weekly([0, 12, 12, 12, 4, 0, 0])  # 40h in four days
    assert sum(ot) == 0 and reg[1] == 12 * H


def test_weekly_only_overtime_starts_at_hour_41() -> None:
    reg, ot = _weekly([0, 10, 10, 10, 10, 5, 0])  # 45h
    assert reg[5] == 0 and ot[5] == 5 * H
    assert sum(reg) == WEEK and sum(ot) == 5 * H


def test_split_totals_matches_split_week() -> None:
    minutes = [0, 600, 600, 600, 600, 300, 0]
    assert split_totals(minutes, None, WEEK) == (WEEK, 5 * H)
    assert split_totals(minutes, DAY, WEEK) == (37 * H, 8 * H)  # optional daily rule: 2h/day over 8
