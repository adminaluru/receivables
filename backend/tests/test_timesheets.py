"""Timesheet API: save/read a week, overtime split, idempotency, validation and access control."""
from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.money import week_start_sunday
from tests.conftest import make_user, make_worker

SUNDAY = date(2026, 9, 27)  # a past week, so no date is "in the future"


def _week(hours: list[float], week_start: date = SUNDAY, notes: dict[int, str] | None = None,
          zero_days: frozenset[int] = frozenset()) -> dict:
    """A week body as the app sends it: 0 hours = left blank (not sent), unless the day is in
    `zero_days`, which the user typed as 0 (a logged 0-hour day)."""
    notes = notes or {}
    return {
        "week_start": week_start.isoformat(),
        "entries": [
            {"work_date": (week_start + timedelta(days=i)).isoformat(), "minutes": int(h * 60), "note": notes.get(i, "")}
            for i, h in enumerate(hours)
            if h or notes.get(i) or i in zero_days
        ],
    }


def test_save_and_read_week_with_overtime(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    body = _week([0, 10, 8, 8, 8, 8, 4], notes={1: "release night"})  # 46h

    r = client.put("/api/timesheets/weekly", headers=h, json=body)
    assert r.status_code == 200, r.text
    week = r.json()
    assert week["total_minutes"] == 46 * 60
    assert week["regular_minutes"] == 40 * 60 and week["overtime_minutes"] == 6 * 60
    # Weekly rule only: the 10-hour Monday is all regular; overtime starts once the week passes 40h (Friday).
    monday = week["days"][1]
    assert {k: v for k, v in monday.items() if k != "entries"} == {
        "work_date": "2026-09-28", "minutes": 600, "entry_type": "work", "regular_minutes": 600, "overtime_minutes": 0,
        "submission_id": None, "locked": False, "logged": True}
    assert [{k: v for k, v in e.items() if k != "id"} for e in monday["entries"]] == [{
        "work_date": "2026-09-28", "assignment_id": None, "internal": False, "client_name": "", "entry_type": "work", "minutes": 600,
        "note": "release night", "billable_override": None}]
    assert (week["days"][5]["regular_minutes"], week["days"][5]["overtime_minutes"]) == (360, 120)
    assert week["days"][6]["regular_minutes"] == 0 and week["days"][6]["overtime_minutes"] == 240
    assert len(week["days"]) == 7 and week["daily_regular_minutes"] is None

    got = client.get("/api/timesheets/weekly", headers=h, params={"day": "2026-09-30"}).json()
    assert got == week


def test_save_is_idempotent_and_replaces_the_week(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    first = client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 8, 8, 8, 8, 0])).json()
    again = client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 8, 8, 8, 8, 0])).json()
    assert first == again

    cleared = client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 0, 0, 0, 0, 0])).json()
    assert cleared["total_minutes"] == 8 * 60
    rows = client.get("/api/timesheets/history", headers=h).json()
    assert rows == [{"submission_id": None, "week_start": "2026-09-27", "week_end": "2026-10-03",
                     "first_day": "2026-09-28", "last_day": "2026-09-28", "days_worked": 1,
                     "total_minutes": 480, "regular_minutes": 480, "overtime_minutes": 0, "status": "draft",
                     "regular_pay_cents": None, "overtime_pay_cents": 0, "total_pay_cents": None}]


def test_weeks_listed_newest_first(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    earlier = SUNDAY - timedelta(weeks=1)
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 0, 0, 0, 0, 0], earlier))
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 9, 10, 11, 12, 0, 0]))  # 42h
    weeks = client.get("/api/timesheets/history", headers=h).json()
    assert [w["week_start"] for w in weeks] == [SUNDAY.isoformat(), earlier.isoformat()]
    assert weeks[0]["overtime_minutes"] == 120


def test_rejects_invalid_weeks(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    not_sunday = _week([8], SUNDAY + timedelta(days=1))
    assert client.put("/api/timesheets/weekly", headers=h, json=not_sunday).status_code == 400

    outside = _week([8])
    outside["entries"][0]["work_date"] = (SUNDAY + timedelta(days=7)).isoformat()
    assert client.put("/api/timesheets/weekly", headers=h, json=outside).status_code == 400

    duplicate = _week([8, 8])
    duplicate["entries"][1]["work_date"] = duplicate["entries"][0]["work_date"]
    assert client.put("/api/timesheets/weekly", headers=h, json=duplicate).status_code == 400

    too_long = _week([25])
    assert client.put("/api/timesheets/weekly", headers=h, json=too_long).status_code == 422

    # future days are allowed: hours can be logged ahead of time
    future_week = week_start_sunday(date.today()) + timedelta(weeks=2)
    assert client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8], future_week)).status_code == 200


def test_users_are_isolated_and_admin_sees_totals_only(client: TestClient, admin_headers: dict) -> None:
    alice_id, alice = make_worker(client, admin_headers, "alice@x.com")
    _, bob = make_user(client, admin_headers, "bob@x.com")
    client.put("/api/timesheets/weekly", headers=alice, json=_week([0, 10, 10, 10, 10, 2, 0], notes={1: "private"}))

    assert client.get("/api/timesheets/history", headers=bob).json() == []
    assert client.get("/api/timesheets/weekly", headers=bob, params={"day": "2026-09-28"}).json()["total_minutes"] == 0

    assert client.get("/api/timesheets/weekly", headers=admin_headers).status_code == 403
    # nothing submitted yet: the admin sees nothing at all
    assert client.get(f"/api/admin/users/{alice_id}/timesheets", headers=admin_headers).json() == []

    client.post(f"/api/timesheets/{SUNDAY}/attachments", headers=alice,
                files={"file": ("s.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")})
    client.post(f"/api/timesheets/{SUNDAY}/submit", headers=alice)
    admin_view = client.get(f"/api/admin/users/{alice_id}/timesheets", headers=admin_headers)
    assert admin_view.status_code == 200
    assert admin_view.json()[0]["overtime_minutes"] == 120
    assert "private" not in admin_view.text

    assert client.get(f"/api/admin/users/{alice_id}/timesheets", headers=alice).status_code == 403


def test_today_for_submitting_is_the_companys_date_not_the_servers(client: TestClient, admin_headers: dict) -> None:
    """7 pm on Tuesday Dec 1 in Chicago is already Wednesday in UTC (the server's zone). Submitting
    then sends Monday and Tuesday only: Wednesday is still the future for the company. Found when the
    seed broke in the week a month ended mid-week, in winter (the seed submits at 6 pm Chicago)."""
    from datetime import datetime, timezone

    from app import clock
    _, h = make_worker(client, admin_headers, "evening@x.com")
    week = date(2026, 11, 29)
    assert client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 8, 8], week)).status_code == 200
    r = client.post(f"/api/timesheets/{week}/attachments", headers=h,
                    files={"file": ("s.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 64, "image/png")})
    assert r.status_code in (200, 201), r.text

    def submitted() -> list[str]:
        days = client.get("/api/timesheets/weekly", headers=h, params={"day": str(week)}).json()["days"]
        return [d["work_date"] for d in days if d["submission_id"] is not None]

    with clock.using(clock.FakeClock(datetime(2026, 12, 2, 1, 0, tzinfo=timezone.utc))) as fake:  # Dec 1, 7 pm
        r = client.post(f"/api/timesheets/{week}/submit", headers=h)
        assert r.status_code == 200, r.text
        assert submitted() == ["2026-11-30", "2026-12-01"]
        again = client.post(f"/api/timesheets/{week}/submit", headers=h)
        assert again.status_code == 400 and "Future dates" in again.json()["detail"]
        fake.move_to(datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc))  # Wednesday 9 am in Chicago
        client.post(f"/api/timesheets/{week}/attachments", headers=h,  # each submission needs its own
                    files={"file": ("s2.png", b"\x89PNG\r\n\x1a\n" + b"\x01" * 64, "image/png")})
        assert client.post(f"/api/timesheets/{week}/submit", headers=h).status_code == 200
        assert submitted() == ["2026-11-30", "2026-12-01", "2026-12-02"]
