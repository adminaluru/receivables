"""Day types (Phase 2, P2-10): work / holiday / time off. The employee sets one type per day; the
approver sees the hours by type; the download has a Type column; pay is exactly as before (D-18)."""
from datetime import timedelta

from fastapi.testclient import TestClient

from tests.conftest import make_worker
from tests.test_timesheet_approvals import _attach, _submit
from tests.test_timesheet_export import WEEK_END, _export, _open, _rows
from tests.test_timesheets import SUNDAY

H = 60


def _days(*days: tuple[int, float, str]) -> dict:
    """(day index from Sunday, hours, type) → a week body."""
    return {"week_start": SUNDAY.isoformat(), "entries": [
        {"work_date": (SUNDAY + timedelta(days=i)).isoformat(), "minutes": int(h * H), "entry_type": t}
        for i, h, t in days]}


def test_each_day_keeps_its_type_and_work_is_the_default(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    body = _days((1, 8, "work"), (2, 8, "holiday"), (3, 8, "time_off"))
    body["entries"].append({"work_date": (SUNDAY + timedelta(days=4)).isoformat(), "minutes": 4 * H})  # no type sent
    r = client.put("/api/timesheets/weekly", headers=h, json=body)
    assert r.status_code == 200, r.text
    types = [d["entry_type"] for d in r.json()["days"]]
    assert types == ["work", "work", "holiday", "time_off", "work", "work", "work"]  # blank days read as work
    assert client.put("/api/timesheets/weekly", headers=h,
                      json=_days((1, 8, "vacation"))).status_code == 422


def test_a_submitted_days_type_cant_change(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    client.put("/api/timesheets/weekly", headers=h, json=_days((1, 8, "holiday")))
    _attach(client, h)
    assert _submit(client, h).status_code == 200
    r = client.put("/api/timesheets/weekly", headers=h, json=_days((1, 8, "work")))
    assert r.status_code == 409
    assert client.put("/api/timesheets/weekly", headers=h, json=_days((1, 8, "holiday"))).status_code == 200


def test_the_approver_sees_hours_by_type_and_pay_is_unchanged(client: TestClient, admin_headers: dict) -> None:
    # 5 × 10 h: 50 h in the week, 10 h of it overtime (weekly, as today), whatever the types.
    _, typed = make_worker(client, admin_headers, "typed@x.com")
    _, plain = make_worker(client, admin_headers, "plain@x.com")
    client.put("/api/timesheets/weekly", headers=typed, json=_days(
        (1, 10, "work"), (2, 10, "holiday"), (3, 10, "time_off"), (4, 10, "time_off"), (5, 10, "work")))
    client.put("/api/timesheets/weekly", headers=plain, json=_days(*((i, 10, "work") for i in range(1, 6))))
    subs = {}
    for name, h in (("typed", typed), ("plain", plain)):
        _attach(client, h)
        r = _submit(client, h)
        assert r.status_code == 200, r.text
        subs[name] = r.json()["submissions"][0]["id"]

    typed_review = client.get(f"/api/admin/timesheets/{subs['typed']}", headers=admin_headers).json()
    plain_review = client.get(f"/api/admin/timesheets/{subs['plain']}", headers=admin_headers).json()
    assert (typed_review["holiday_minutes"], typed_review["time_off_minutes"]) == (10 * H, 20 * H)
    assert (plain_review["holiday_minutes"], plain_review["time_off_minutes"]) == (0, 0)
    pay = ("total_minutes", "regular_minutes", "overtime_minutes", "regular_pay_cents", "overtime_pay_cents")
    assert {k: typed_review[k] for k in pay} == {k: plain_review[k] for k in pay}

    # Sent back, the days are released, but the review still shows what was sent.
    r = client.post(f"/api/admin/timesheets/{subs['typed']}/return", headers=admin_headers, json={"comment": "Fix"})
    assert r.status_code == 200, r.text
    again = client.get(f"/api/admin/timesheets/{subs['typed']}", headers=admin_headers).json()
    assert (again["status"], again["holiday_minutes"], again["time_off_minutes"]) == ("returned", 10 * H, 20 * H)


def test_the_download_has_assignment_and_type_columns(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    client.put("/api/timesheets/weekly", headers=h, json=_days((1, 8, "work"), (2, 8, "holiday"), (3, 4, "time_off")))
    _attach(client, h)
    _submit(client, h)
    daily = _rows(_open(_export(client, admin_headers, uid, SUNDAY, WEEK_END)), "daily-hours.csv")
    assert [(d["Date"], d["Assignment"], d["Type"]) for d in daily] == [
        ("2026-09-28", "Not assigned", "Work"), ("2026-09-29", "Not assigned", "Holiday"),
        ("2026-09-30", "Not assigned", "Time off"), ("Total", "", "")]
