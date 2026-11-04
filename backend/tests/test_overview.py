"""Monthly overview (landing page): hours and expenses for one calendar month, week by week."""
import io

from fastapi.testclient import TestClient

from tests.conftest import FAKE_JPEG, make_user, make_worker, upload
from tests.test_timesheets import _week

H = 60
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _overview(client: TestClient, h: dict, day: str) -> dict:
    r = client.get("/api/overview/monthly", headers=h, params={"day": day})
    assert r.status_code == 200, r.text
    return r.json()


def _receipt(client: TestClient, h: dict, day: str, cents: int, content: bytes) -> None:
    rid = upload(client, h, content)["receipt_id"]
    body = {"merchant": "Shop", "receipt_date": day, "subtotal_cents": cents, "tax_cents": 0, "tip_cents": 0,
            "total_cents": cents, "line_items": [{"description": "x", "amount_cents": cents, "category": "Groceries"}]}
    assert client.post(f"/api/receipts/{rid}/confirm", headers=h, json=body).status_code == 200


def test_empty_month_has_every_week_zero_filled(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    o = _overview(client, h, "2026-10-01")
    assert (o["month_start"], o["month_end"]) == ("2026-10-01", "2026-10-31")
    assert [w["week_start"] for w in o["weeks"]] == ["2026-09-27", "2026-10-04", "2026-10-11", "2026-10-18", "2026-10-25"]
    assert all(w["regular_minutes"] == w["overtime_minutes"] == w["expense_cents"] == 0 for w in o["weeks"])
    assert o["total_minutes"] == 0 and o["expense_cents"] == 0 and o["total_pay_cents"] == 0
    assert o["by_category"] == []


def test_week_spanning_two_months_is_split_by_day(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8, 8, 8, 10, 8]))  # Mon Sep 28 .. Fri Oct 2
    october = _overview(client, h, "2026-10-15")
    assert october["weeks"][0]["regular_minutes"] == 16 * H  # Thu Oct 1 (8 + 2 OT) and Fri Oct 2 (8)
    assert october["weeks"][0]["overtime_minutes"] == 2 * H
    assert october["total_minutes"] == 18 * H
    september = _overview(client, h, "2026-09-10")
    assert september["total_minutes"] == 24 * H and september["overtime_minutes"] == 0


def test_expenses_follow_receipt_date(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    _receipt(client, h, "2026-10-01", 1000, FAKE_JPEG + b"1")
    _receipt(client, h, "2026-10-14", 2500, FAKE_JPEG + b"2")
    _receipt(client, h, "2026-09-30", 999, FAKE_JPEG + b"3")
    upload(client, h, FAKE_JPEG + b"4")  # left unconfirmed: not counted, reported as pending
    o = _overview(client, h, "2026-10-01")
    assert o["expense_cents"] == 3500 and o["receipt_count"] == 2
    assert [w["expense_cents"] for w in o["weeks"]] == [1000, 0, 2500, 0, 0]
    assert o["by_category"] == [{"category": "Groceries", "amount_cents": 3500}]
    assert o["pending_review_count"] == 1


def test_hours_by_approval_and_pay(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com", 2000, 3000)
    client.put("/api/timesheets/weekly", headers=h, json={  # Mon 10h, Tue 8h (weekly overtime rule: all regular)
        "week_start": "2026-10-04",
        "entries": [{"work_date": "2026-10-05", "minutes": 600}, {"work_date": "2026-10-06", "minutes": 480}],
    })
    client.post("/api/timesheets/2026-10-04/attachments", headers=h, files={"file": ("s.png", io.BytesIO(PNG), "image/png")})
    client.post("/api/timesheets/2026-10-04/submit", headers=h)  # Mon + Tue submitted
    client.put("/api/timesheets/weekly", headers=h, json={
        "week_start": "2026-10-04", "entries": [{"work_date": "2026-10-07", "minutes": 300}],  # Wed, not submitted
    })
    o = _overview(client, h, "2026-10-07")
    assert o["hours_by_approval"] == {"approved_minutes": 0, "submitted_minutes": 18 * H, "not_submitted_minutes": 5 * H}
    assert o["regular_pay_cents"] == (18 + 5) * 2000 and o["overtime_pay_cents"] == 0
    assert o["total_pay_cents"] == 23 * 2000

    sub_id = client.get("/api/admin/timesheets", headers=admin_headers).json()[0]["id"]
    client.post(f"/api/admin/timesheets/{sub_id}/approve", headers=admin_headers)
    assert _overview(client, h, "2026-10-07")["hours_by_approval"]["approved_minutes"] == 18 * H
    assert client.get("/api/overview/monthly", headers=admin_headers).status_code == 403

    # the admin sees the same overview for this user from the admin portal
    admin_view = client.get(f"/api/admin/users/{uid}/overview/monthly", headers=admin_headers, params={"day": "2026-10-07"})
    assert admin_view.status_code == 200 and admin_view.json() == _overview(client, h, "2026-10-07")
    assert client.get(f"/api/admin/users/{uid}/overview/monthly", headers=h).status_code == 403
    assert client.get("/api/admin/users/9999/overview/monthly", headers=admin_headers).status_code == 404


def test_overview_pay_matches_the_frozen_submissions(client: TestClient, admin_headers: dict) -> None:
    """Regression: the overview used to re-split hours by calendar day and re-price them, so its pay
    could differ from what was submitted and approved. It must equal the frozen amounts."""
    from tests.conftest import approve_rates

    uid, h = make_worker(client, admin_headers, "u@x.com", 2000, 3000)
    ws = "2026-09-06"  # Sun 6 – Sat 12 Sep, entirely inside September
    shot = lambda b: {"file": ("s.png", io.BytesIO(PNG + b), "image/png")}  # noqa: E731
    client.put("/api/timesheets/weekly", headers=h, json={"week_start": ws, "entries": [
        {"work_date": f"2026-09-{d:02d}", "minutes": 480} for d in range(8, 13)]})  # Tue–Sat 8h = 40h
    client.post(f"/api/timesheets/{ws}/attachments", headers=h, files=shot(b"a"))
    a = client.post(f"/api/timesheets/{ws}/submit", headers=h).json()["submissions"][0]
    assert a["total_pay_cents"] == 40 * 2000

    approve_rates(client, admin_headers, uid, h, 2500, 4000)  # new rates, then the forgotten Monday
    client.put("/api/timesheets/weekly", headers=h, json={"week_start": ws, "entries": [
        {"work_date": "2026-09-07", "minutes": 480}]})
    client.post(f"/api/timesheets/{ws}/attachments", headers=h, files=shot(b"b"))
    b = client.post(f"/api/timesheets/{ws}/submit", headers=h).json()["submissions"][1]
    assert (b["regular_minutes"], b["overtime_minutes"], b["total_pay_cents"]) == (0, 8 * H, 8 * 4000)

    o = _overview(client, h, "2026-09-15")
    assert o["total_pay_cents"] == a["total_pay_cents"] + b["total_pay_cents"]
    assert (o["regular_pay_cents"], o["overtime_pay_cents"]) == (40 * 2000, 8 * 4000)
