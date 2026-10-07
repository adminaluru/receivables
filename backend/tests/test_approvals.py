"""Submitting receipts to the admin: per week, locked afterwards, read-only for the admin."""
from datetime import date

from fastapi.testclient import TestClient

from tests.conftest import FAKE_JPEG, make_user, upload
from tests.test_timesheets import SUNDAY

RECEIPT_DAY = date(2026, 9, 29)  # inside the week starting SUNDAY


def _confirm(client: TestClient, h: dict, content: bytes = FAKE_JPEG) -> int:
    rid = upload(client, h, content)["receipt_id"]
    body = {
        "merchant": "Mock Mart", "receipt_date": RECEIPT_DAY.isoformat(),
        "subtotal_cents": 1000, "tax_cents": 0, "tip_cents": 0, "total_cents": 1000,
        "line_items": [{"description": "Milk", "amount_cents": 1000, "category": "Groceries"}],
    }
    assert client.post(f"/api/receipts/{rid}/confirm", headers=h, json=body).status_code == 200
    return rid


def test_submit_week_locks_receipts(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    rid = _confirm(client, h)
    report = client.get("/api/reports/weekly", headers=h, params={"day": RECEIPT_DAY.isoformat()}).json()
    assert report["unsubmitted_count"] == 1

    r = client.post("/api/receipts/submit", headers=h, json={"week_start": SUNDAY.isoformat()})
    assert r.status_code == 200 and r.json()["submitted_count"] == 1
    assert client.get(f"/api/receipts/{rid}", headers=h).json()["submitted_at"] is not None

    # locked: no edits, no delete; submitting again is a harmless no-op
    receipt = client.get(f"/api/receipts/{rid}", headers=h).json()
    edit = {**receipt, "line_items": [{"description": "x", "amount_cents": 1000, "category": "Other"}]}
    assert client.post(f"/api/receipts/{rid}/confirm", headers=h, json=edit).status_code == 409
    assert client.delete(f"/api/receipts/{rid}", headers=h).status_code == 409
    again = client.post("/api/receipts/submit", headers=h, json={"week_start": SUNDAY.isoformat()})
    assert again.json()["submitted_count"] == 0

    report = client.get("/api/reports/weekly", headers=h, params={"day": RECEIPT_DAY.isoformat()}).json()
    assert report["unsubmitted_count"] == 0 and report["total_cents"] == 1000


def test_delete_and_reupload_before_submitting(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    rid = _confirm(client, h)
    assert client.delete(f"/api/receipts/{rid}", headers=h).status_code == 204
    again = upload(client, h)  # same photo: a fresh receipt, not a duplicate (SQLite may reuse the id)
    assert again["duplicate"] is False
    fresh = client.get(f"/api/receipts/{again['receipt_id']}", headers=h).json()
    assert fresh["status"] == "needs_review" and fresh["line_items"] == []


def test_submit_week_requires_sunday(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    r = client.post("/api/receipts/submit", headers=h, json={"week_start": RECEIPT_DAY.isoformat()})
    assert r.status_code == 400


def test_admin_sees_only_submitted_receipts_read_only(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    other_id, other = make_user(client, admin_headers, "o@x.com")
    unsubmitted = _confirm(client, h, FAKE_JPEG + b"a")
    params = {"week_start": SUNDAY.isoformat()}
    assert client.get(f"/api/admin/users/{uid}/receipts", headers=admin_headers, params=params).json() == []
    assert client.get(f"/api/admin/users/{uid}/receipts/{unsubmitted}", headers=admin_headers).status_code == 404

    client.post("/api/receipts/submit", headers=h, json={"week_start": SUNDAY.isoformat()})
    listed = client.get(f"/api/admin/users/{uid}/receipts", headers=admin_headers, params=params).json()
    assert [r["id"] for r in listed] == [unsubmitted]
    assert client.get(f"/api/admin/users/{uid}/receipts/{unsubmitted}", headers=admin_headers).status_code == 200
    image = client.get(f"/api/admin/users/{uid}/receipts/{unsubmitted}/image", headers=admin_headers)
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"

    # the receipt id under a different user's URL is not found; users can't use admin routes
    assert client.get(f"/api/admin/users/{other_id}/receipts/{unsubmitted}", headers=admin_headers).status_code == 404
    assert client.get(f"/api/admin/users/{uid}/receipts", headers=other, params=params).status_code == 403
    # still no admin write path to receipts
    assert client.delete(f"/api/admin/users/{uid}/receipts/{unsubmitted}", headers=admin_headers).status_code == 405
