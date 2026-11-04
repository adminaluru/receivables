"""Timesheet submissions: screenshots → submit the days logged so far (one row per submission)
→ admin approves or sends back. Plus pay rates and weekly pay."""
import io
from datetime import date, timedelta

from fastapi.testclient import TestClient

from tests.conftest import approve_rates, make_user, make_worker
from tests.test_timesheets import SUNDAY, _week

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
H = 60


def _attach(client: TestClient, h: dict, content: bytes = PNG, week: date = SUNDAY):
    return client.post(f"/api/timesheets/{week}/attachments", headers=h,
                       files={"file": ("approved.png", io.BytesIO(content), "image/png")})


def _save(client: TestClient, h: dict, hours: list[float]):
    return client.put("/api/timesheets/weekly", headers=h, json=_week(hours))


def _submit(client: TestClient, h: dict):
    return client.post(f"/api/timesheets/{SUNDAY}/submit", headers=h)


def _rates(client: TestClient, h: dict, hourly: int | None, overtime: int | None):
    return client.put("/api/timesheets/rates", headers=h,
                      json={"hourly_rate_cents": hourly, "overtime_rate_cents": overtime})


# ------------------------------------------------------------------ screenshots + submit
def test_screenshots_are_idempotent_and_removable(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    first = _attach(client, h)
    assert first.status_code == 200 and len(first.json()["pending_attachments"]) == 1
    assert len(_attach(client, h).json()["pending_attachments"]) == 1  # same bytes: no duplicate
    aid = first.json()["pending_attachments"][0]["id"]
    assert client.get(f"/api/timesheets/{SUNDAY}/attachments/{aid}", headers=h).status_code == 200
    removed = client.delete(f"/api/timesheets/{SUNDAY}/attachments/{aid}", headers=h)
    assert removed.status_code == 200 and removed.json()["pending_attachments"] == []
    assert _attach(client, h, b"not an image").status_code == 415


def test_submit_requires_new_hours_and_a_screenshot(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    assert _submit(client, h).status_code == 400  # nothing at all
    _attach(client, h)
    assert _submit(client, h).status_code == 400  # no hours
    _save(client, h, [0, 8])
    assert _submit(client, h).status_code == 200
    assert _submit(client, h).status_code == 400  # nothing new since


def test_submit_part_of_a_week_then_the_rest(client: TestClient, admin_headers: dict) -> None:
    """Mon–Wed submitted first; Thu–Fri stay open and become a second row."""
    uid, h = make_worker(client, admin_headers, "u@x.com")
    _save(client, h, [0, 8, 8, 8])
    _attach(client, h)
    week = _submit(client, h).json()

    assert [d["locked"] for d in week["days"]] == [False, True, True, True, False, False, False]
    assert week["pending_minutes"] == 0 and week["pending_attachments"] == []
    first = week["submissions"][0]
    assert (first["first_day"], first["last_day"], first["days_worked"]) == ("2026-09-28", "2026-09-30", 3)
    assert first["status"] == "submitted" and first["total_minutes"] == 24 * H

    # Thu + Fri can still be logged; submitted days may be resent unchanged but not changed
    assert _save(client, h, [0, 8, 8, 8, 10, 8]).status_code == 200
    assert _save(client, h, [0, 9, 8, 8, 10, 8]).status_code == 409
    omitted = client.put("/api/timesheets/weekly", headers=h, json={  # submitted days left out: kept
        "week_start": SUNDAY.isoformat(),
        "entries": [{"work_date": "2026-10-01", "minutes": 600}, {"work_date": "2026-10-02", "minutes": 480}],
    })
    assert omitted.status_code == 200 and omitted.json()["total_minutes"] == 42 * H

    assert _submit(client, h).status_code == 400  # new hours, but no screenshot for them yet
    _attach(client, h, PNG + b"2")
    week = _submit(client, h).json()
    assert len(week["submissions"]) == 2
    second = week["submissions"][1]
    assert (second["first_day"], second["last_day"], second["days_worked"]) == ("2026-10-01", "2026-10-02", 2)
    assert second["total_minutes"] == 18 * H and second["overtime_minutes"] == 2 * H
    assert all(d["locked"] for d in week["days"] if d["minutes"])

    queue = client.get("/api/admin/timesheets", headers=admin_headers).json()
    assert [(q["user_id"], q["first_day"]) for q in queue] == [(uid, "2026-09-28"), (uid, "2026-10-01")]
    # history: one row per submission, nothing left unsubmitted
    rows = client.get("/api/timesheets/history", headers=h).json()
    assert [(r["first_day"], r["last_day"], r["status"]) for r in rows] == [
        ("2026-09-28", "2026-09-30", "submitted"), ("2026-10-01", "2026-10-02", "submitted"),
    ]


def test_history_shows_submitted_rows_then_unsubmitted_days(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _save(client, h, [0, 10, 10, 10])
    _attach(client, h)
    _submit(client, h)
    _save(client, h, [0, 10, 10, 10, 9, 8])  # Thu + Fri logged, not submitted yet
    rows = client.get("/api/timesheets/history", headers=h).json()
    assert [(r["first_day"], r["last_day"], r["status"], r["total_minutes"]) for r in rows] == [
        ("2026-09-28", "2026-09-30", "submitted", 30 * H),
        ("2026-10-01", "2026-10-02", "draft", 17 * H),
    ]
    assert rows[0]["submission_id"] is not None and rows[1]["submission_id"] is None


def test_future_days_are_never_submitted(client: TestClient, admin_headers: dict) -> None:
    """Hours may be logged ahead of time, but only days up to today go out; later days stay drafts."""
    _, h = make_worker(client, admin_headers, "u@x.com")
    today = date.today()
    ws = today - timedelta(days=(today.weekday() + 1) % 7)  # this week's Sunday
    tomorrow = today + timedelta(days=1)
    week = {"week_start": ws.isoformat(), "entries": [
        {"work_date": today.isoformat(), "minutes": 480},
        {"work_date": tomorrow.isoformat(), "minutes": 480},
    ]}
    if tomorrow > ws + timedelta(days=6):  # today is Saturday: tomorrow is next week, log it there
        week["entries"] = week["entries"][:1]
    assert client.put("/api/timesheets/weekly", headers=h, json=week).status_code == 200
    _attach(client, h, week=ws)
    result = client.post(f"/api/timesheets/{ws}/submit", headers=h).json()
    locked = {d["work_date"]: d["locked"] for d in result["days"]}
    assert locked[today.isoformat()] is True
    assert locked.get(tomorrow.isoformat(), False) is False  # still an editable draft
    assert result["submissions"][0]["last_day"] == today.isoformat()


def test_only_future_days_cannot_be_submitted(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    next_sunday = date.today() + timedelta(days=7 - (date.today().weekday() + 1) % 7)
    client.put("/api/timesheets/weekly", headers=h, json={
        "week_start": next_sunday.isoformat(),
        "entries": [{"work_date": (next_sunday + timedelta(days=1)).isoformat(), "minutes": 480}],
    })
    _attach(client, h, week=next_sunday)
    r = client.post(f"/api/timesheets/{next_sunday}/submit", headers=h)
    assert r.status_code == 400 and "Future dates" in r.json()["detail"]


def test_weekly_cap_counts_days_submitted_earlier(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _save(client, h, [0, 8, 8, 8])
    _attach(client, h)
    _submit(client, h)
    _save(client, h, [0, 8, 8, 8, 10, 8, 8])  # Thu 10, Fri 8, Sat 8 → 50h week
    _attach(client, h, PNG + b"2")
    second = _submit(client, h).json()["submissions"][1]
    assert second["regular_minutes"] == 16 * H and second["overtime_minutes"] == 10 * H


def test_approve_one_row_send_back_another(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _save(client, h, [0, 8, 8])
    _attach(client, h)
    first_id = _submit(client, h).json()["submissions"][0]["id"]
    _save(client, h, [0, 8, 8, 8])
    _attach(client, h, PNG + b"2")
    second_id = _submit(client, h).json()["submissions"][1]["id"]

    assert client.post(f"/api/admin/timesheets/{first_id}/approve", headers=h).status_code == 403
    assert client.post(f"/api/admin/timesheets/{first_id}/approve", headers=admin_headers).json()["status"] == "approved"
    assert client.post(f"/api/admin/timesheets/{first_id}/approve", headers=admin_headers).status_code == 409
    assert client.post(f"/api/admin/timesheets/{second_id}/return", headers=admin_headers,
                       json={"comment": "  "}).status_code == 400
    returned = client.post(f"/api/admin/timesheets/{second_id}/return", headers=admin_headers,
                           json={"comment": "Wednesday looks wrong"}).json()
    assert returned["status"] == "returned" and returned["admin_comment"] == "Wednesday looks wrong"

    week = client.get("/api/timesheets/weekly", headers=h, params={"day": SUNDAY.isoformat()}).json()
    assert [d["locked"] for d in week["days"][1:4]] == [True, True, False]  # only Wednesday reopened
    assert len(week["pending_attachments"]) == 1  # screenshot carried over, no re-upload needed
    # history: the approved row, then Wednesday back among the unsubmitted days
    rows = client.get("/api/timesheets/history", headers=h).json()
    assert [(r["status"], r["first_day"], r["last_day"]) for r in rows] == [
        ("approved", "2026-09-28", "2026-09-29"), ("draft", "2026-09-30", "2026-09-30"),
    ]

    _save(client, h, [0, 8, 8, 7])
    week = _submit(client, h).json()
    assert [s["status"] for s in week["submissions"]] == ["approved", "returned", "submitted"]
    assert week["submissions"][2]["total_minutes"] == 7 * H

    # the returned row keeps its screenshot for the record, even after the draft copy is gone
    shot = returned["attachments"][0]["id"]
    assert client.get(f"/api/admin/timesheets/{second_id}/attachments/{shot}", headers=admin_headers).status_code == 200


def test_returned_screenshot_file_survives_removing_the_draft_copy(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _save(client, h, [0, 8])
    _attach(client, h)
    sub_id = _submit(client, h).json()["submissions"][0]["id"]
    returned = client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers, json={"comment": "x"}).json()
    week = client.get("/api/timesheets/weekly", headers=h, params={"day": SUNDAY.isoformat()}).json()
    copy_id = week["pending_attachments"][0]["id"]
    assert client.delete(f"/api/timesheets/{SUNDAY}/attachments/{copy_id}", headers=h).status_code == 200
    original = returned["attachments"][0]["id"]
    assert client.get(f"/api/admin/timesheets/{sub_id}/attachments/{original}", headers=admin_headers).status_code == 200
    # and the submitted (returned) screenshot itself can't be removed by the user
    assert client.delete(f"/api/timesheets/{SUNDAY}/attachments/{original}", headers=h).status_code == 409


def test_admin_never_sees_drafts(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _save(client, h, [0, 8])
    aid = _attach(client, h).json()["pending_attachments"][0]["id"]
    assert client.get("/api/admin/timesheets", headers=admin_headers).json() == []
    draft_id = 1  # the only submission row in a fresh database
    assert client.get(f"/api/admin/timesheets/{draft_id}", headers=admin_headers).status_code == 404
    assert client.get(f"/api/admin/timesheets/{draft_id}/attachments/{aid}", headers=admin_headers).status_code == 404
    assert client.post(f"/api/admin/timesheets/{draft_id}/approve", headers=admin_headers).status_code == 404
    assert client.get("/api/admin/timesheets", headers=admin_headers,
                      params={"status_filter": "draft"}).status_code == 400


def test_screenshot_for_another_week_is_separate(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    other_week = SUNDAY - timedelta(weeks=1)
    a = _attach(client, h).json()["pending_attachments"][0]["id"]
    b = _attach(client, h, week=other_week).json()["pending_attachments"][0]["id"]  # same image
    client.delete(f"/api/timesheets/{other_week}/attachments/{b}", headers=h)
    assert client.get(f"/api/timesheets/{SUNDAY}/attachments/{a}", headers=h).status_code == 200
    assert client.get(f"/api/timesheets/{other_week}/attachments/{a}", headers=h).status_code == 404


# ------------------------------------------------------------------ pay rates (admin-approved) + pay
def _rates(client: TestClient, h: dict, hourly: int | None, overtime: int | None):
    return client.put("/api/timesheets/rates", headers=h,
                      json={"hourly_rate_cents": hourly, "overtime_rate_cents": overtime})


def test_rate_request_needs_admin_approval(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    status = client.get("/api/timesheets/rates", headers=h).json()
    assert status["approved"] == {"hourly_rate_cents": None, "overtime_rate_cents": None}
    assert status["requested"] is None
    assert _rates(client, h, -1, 3750).status_code == 422
    assert _rates(client, h, 2500, None).status_code == 422  # both rates required

    status = _rates(client, h, 2500, 3750).json()
    assert status["requested"] == {"hourly_rate_cents": 2500, "overtime_rate_cents": 3750}
    assert status["approved"]["hourly_rate_cents"] is None  # not used for pay yet
    seen = {"hourly_rate_cents": 2500, "overtime_rate_cents": 3750}
    assert client.post(f"/api/admin/users/{uid}/rates/approve", headers=h, json=seen).status_code == 403
    queue = client.get("/api/admin/rate-requests", headers=admin_headers).json()
    assert [q["user_id"] for q in queue] == [uid]

    status = client.post(f"/api/admin/users/{uid}/rates/approve", headers=admin_headers, json=seen).json()
    assert status["approved"] == {"hourly_rate_cents": 2500, "overtime_rate_cents": 3750}
    assert status["requested"] is None
    assert client.get("/api/admin/rate-requests", headers=admin_headers).json() == []
    assert client.post(f"/api/admin/users/{uid}/rates/approve", headers=admin_headers, json=seen).status_code == 404


def test_admin_approves_only_the_rates_they_saw(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    _rates(client, h, 2500, 3750)
    seen = client.get("/api/admin/rate-requests", headers=admin_headers).json()[0]["requested"]
    _rates(client, h, 9000, 13500)  # user changes the request while the admin is looking
    r = client.post(f"/api/admin/users/{uid}/rates/approve", headers=admin_headers, json=seen)
    assert r.status_code == 409
    assert client.get("/api/timesheets/rates", headers=h).json()["approved"]["hourly_rate_cents"] is None


def test_rejected_or_cancelled_request_keeps_approved_rates(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com", 2000, 3000)
    _rates(client, h, 9000, 9000)
    assert client.post(f"/api/admin/users/{uid}/rates/reject", headers=admin_headers,
                       json={"comment": "  "}).status_code in (400, 422)
    status = client.post(f"/api/admin/users/{uid}/rates/reject", headers=admin_headers,
                         json={"comment": "Contract says $22"}).json()
    assert status["approved"] == {"hourly_rate_cents": 2000, "overtime_rate_cents": 3000}
    assert status["requested"] is None and status["admin_comment"] == "Contract says $22"

    _rates(client, h, 2200, 3300)
    status = client.delete("/api/timesheets/rates/request", headers=h).json()
    assert status["requested"] is None and status["approved"]["hourly_rate_cents"] == 2000


def test_submit_requires_approved_rates(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    _save(client, h, [0, 8])
    _attach(client, h)
    _rates(client, h, 2000, 3000)  # requested, not approved
    r = _submit(client, h)
    assert r.status_code == 400 and "admin approval" in r.json()["detail"]
    client.post(f"/api/admin/users/{uid}/rates/approve", headers=admin_headers,
                json={"hourly_rate_cents": 2000, "overtime_rate_cents": 3000})
    assert _submit(client, h).status_code == 200


def test_weekly_pay_from_rates(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com", 2500, 3750)
    # Overtime is weekly only: 45h in the week → 40 regular + 5 OT, however the days are split.
    week = _save(client, h, [0, 12, 12, 11, 10]).json()
    assert (week["regular_minutes"], week["overtime_minutes"]) == (40 * H, 5 * H)
    assert week["daily_regular_minutes"] is None
    assert week["regular_pay_cents"] == 100000  # 40 × $25
    assert week["overtime_pay_cents"] == 18750  # 5 × $37.50
    assert week["total_pay_cents"] == 118750
    assert client.get("/api/timesheets/history", headers=h).json()[0]["total_pay_cents"] == 118750


def test_approved_timesheet_shows_the_pay_frozen_at_submission(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com", 2000, 3000)
    _save(client, h, [0, 10])
    _attach(client, h)
    sub = _submit(client, h).json()["submissions"][0]
    assert (sub["regular_pay_cents"], sub["overtime_pay_cents"], sub["total_pay_cents"]) == (20000, 0, 20000)
    assert (sub["hourly_rate_cents"], sub["overtime_rate_cents"]) == (2000, 3000)

    approve_rates(client, admin_headers, uid, h, 2500, 3500)  # raise after submitting
    approved = client.post(f"/api/admin/timesheets/{sub['id']}/approve", headers=admin_headers).json()
    assert approved["total_pay_cents"] == 20000 and approved["hourly_rate_cents"] == 2000  # exact amount sent

    week = _save(client, h, [0, 10, 8]).json()  # Tue pending at the new rate
    assert week["submissions"][0]["total_pay_cents"] == 20000  # never changes
    assert week["total_pay_cents"] == 20000 + 8 * 2500


def test_overtime_is_shared_correctly_across_batches(client: TestClient, admin_headers: dict) -> None:
    """Regression: a batch's overtime = (week so far including it) − (what earlier batches froze).
    Earlier, a short last day after a long batch was paid as overtime twice or not at all."""
    _, h = make_worker(client, admin_headers, "u@x.com", 2000, 3000)
    _save(client, h, [0, 10, 10, 10, 10])  # 40h, all regular
    _attach(client, h)
    first = _submit(client, h).json()["submissions"][0]
    assert (first["regular_minutes"], first["overtime_minutes"]) == (40 * H, 0)
    _save(client, h, [0, 10, 10, 10, 10, 5])  # Fri 5h → all overtime
    _attach(client, h, PNG + b"2")
    second = _submit(client, h).json()["submissions"][1]
    assert (second["regular_minutes"], second["overtime_minutes"]) == (0, 5 * H)
    assert second["total_pay_cents"] == 5 * 3000
    week = client.get("/api/timesheets/weekly", headers=h, params={"day": SUNDAY.isoformat()}).json()
    assert (week["regular_minutes"], week["overtime_minutes"]) == (40 * H, 5 * H)
    assert week["total_pay_cents"] == 40 * 2000 + 5 * 3000


def test_week_decided_oldest_first_and_returns_cascade(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _save(client, h, [0, 8])
    _attach(client, h)
    first = _submit(client, h).json()["submissions"][0]["id"]
    _save(client, h, [0, 8, 8])
    _attach(client, h, PNG + b"2")
    second = _submit(client, h).json()["submissions"][1]["id"]

    r = client.post(f"/api/admin/timesheets/{second}/approve", headers=admin_headers)
    assert r.status_code == 409  # its overtime builds on the first one
    client.post(f"/api/admin/timesheets/{first}/return", headers=admin_headers, json={"comment": "Monday is wrong"})
    later = client.get(f"/api/admin/timesheets/{second}", headers=admin_headers).json()
    assert later["status"] == "returned" and later["admin_comment"] == "Monday is wrong"
    week = client.get("/api/timesheets/weekly", headers=h, params={"day": SUNDAY.isoformat()}).json()
    assert not any(d["locked"] for d in week["days"])
    assert len(week["pending_attachments"]) == 2  # both screenshots carried back


def test_rates_requested_but_not_approved_mean_no_pay_figure(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    _rates(client, h, 2000, 3000)
    week = _save(client, h, [0, 8]).json()
    assert week["regular_pay_cents"] is None and week["total_pay_cents"] is None
    assert week["overtime_pay_cents"] == 0  # no OT hours: nothing to pay, rate or not


# ------------------------------------------------------------------ logged 0-hour days
def test_zero_hour_days_are_kept_submitted_and_locked(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    r = client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 0, 8], zero_days=frozenset({2})))
    days = r.json()["days"]
    assert [(d["minutes"], d["logged"]) for d in days[:4]] == [(0, False), (480, True), (0, True), (480, True)]

    _attach(client, h)
    week = _submit(client, h).json()
    sub = week["submissions"][0]
    assert (sub["first_day"], sub["last_day"], sub["days_worked"]) == ("2026-09-28", "2026-09-30", 2)
    assert [d["locked"] for d in week["days"][:4]] == [False, True, True, True]  # the 0-hour Tuesday too
    client.post(f"/api/admin/timesheets/{sub['id']}/approve", headers=admin_headers)

    # after approval the 0 can't be changed to hours
    edit = client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 5, 8]))
    assert edit.status_code == 409
    week = client.get("/api/timesheets/weekly", headers=h, params={"day": SUNDAY.isoformat()}).json()
    assert (week["days"][2]["minutes"], week["days"][2]["locked"], week["days"][2]["logged"]) == (0, True, True)


def test_a_week_of_only_zero_hours_can_be_submitted_without_pay_rates(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")  # no approved rates
    _save_zero = _week([0, 0, 0], zero_days=frozenset({1, 2}))
    client.put("/api/timesheets/weekly", headers=h, json=_save_zero)
    _attach(client, h)
    sub = _submit(client, h).json()["submissions"][0]
    assert (sub["total_minutes"], sub["days_worked"], sub["total_pay_cents"]) == (0, 0, 0)
    # but real hours still need approved rates
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 0, 0, 8], zero_days=frozenset({1, 2})))
    _attach(client, h, PNG + b"2")
    assert _submit(client, h).status_code == 400


# ------------------------------------------------------------------ sent-back acknowledgement
def test_sent_back_timesheet_waits_for_acknowledgement(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    _, other = make_worker(client, admin_headers, "v@x.com")
    _save(client, h, [0, 8])
    _attach(client, h)
    sub_id = _submit(client, h).json()["submissions"][0]["id"]
    assert client.get("/api/timesheets/returned", headers=h).json() == []
    # only a sent-back submission can be acknowledged
    assert client.post(f"/api/timesheets/submissions/{sub_id}/acknowledge", headers=h).status_code == 404

    client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers, json={"comment": "Monday is wrong"})
    pending = client.get("/api/timesheets/returned", headers=h).json()
    assert [(p["id"], p["admin_comment"], p["acknowledged_at"]) for p in pending] == [(sub_id, "Monday is wrong", None)]
    # another user can't see or acknowledge it
    assert client.get("/api/timesheets/returned", headers=other).json() == []
    assert client.post(f"/api/timesheets/submissions/{sub_id}/acknowledge", headers=other).status_code == 404

    first = client.post(f"/api/timesheets/submissions/{sub_id}/acknowledge", headers=h).json()
    again = client.post(f"/api/timesheets/submissions/{sub_id}/acknowledge", headers=h).json()
    assert first["acknowledged_at"] is not None and again["acknowledged_at"] == first["acknowledged_at"]
    assert client.get("/api/timesheets/returned", headers=h).json() == []
    review = client.get(f"/api/admin/timesheets/{sub_id}", headers=admin_headers).json()
    assert review["acknowledged_at"] == first["acknowledged_at"]
