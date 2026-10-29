"""Negative scenarios: bad tokens, wrong credentials, oversized or invalid input, cross-user
access and decisions on submissions that are already decided."""
import io
from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient

from tests.conftest import (
    ADMIN_PASSWORD,
    FAKE_JPEG,
    login,
    make_user,
    make_worker,
    upload,
)
from tests.test_timesheets import SUNDAY, _week

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
SECRET = "x" * 40  # JWT_SECRET set by the test fixture
TOO_BIG = 10 * 1024 * 1024 + 1  # one byte over the default 10 MB limit


def _attach(client: TestClient, h: dict, content: bytes = PNG):
    return client.post(f"/api/timesheets/{SUNDAY}/attachments", headers=h,
                       files={"file": ("s.png", io.BytesIO(content), "image/png")})


def _confirm_body(**overrides) -> dict:
    body = {"merchant": "Shop", "receipt_date": "2026-09-29", "subtotal_cents": 500, "tax_cents": 0, "tip_cents": 0,
            "total_cents": 500, "line_items": [{"description": "x", "amount_cents": 500, "category": "Groceries"}]}
    return {**body, **overrides}


# ------------------------------------------------------------------ tokens & accounts
def test_forged_malformed_and_expired_tokens_are_rejected(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    now = datetime.now(timezone.utc)
    expired = jwt.encode({"sub": str(uid), "iat": now - timedelta(hours=9), "exp": now - timedelta(hours=1)}, SECRET, "HS256")
    forged = jwt.encode({"sub": str(uid), "exp": now + timedelta(hours=1)}, "not-the-secret-" * 3, "HS256")
    for token in (expired, forged, "garbage", ""):
        assert client.get("/api/receipts", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    # a valid signature for a user that does not exist
    ghost = jwt.encode({"sub": "9999", "exp": now + timedelta(hours=1)}, SECRET, "HS256")
    assert client.get("/api/receipts", headers={"Authorization": f"Bearer {ghost}"}).status_code == 401


def test_role_in_token_is_not_trusted(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    # current token version (2: temporary password issued, then changed once in make_user) and the
    # user's real company (1, Kalven), so only the role claim is wrong
    fake_admin = jwt.encode({"sub": str(uid), "cid": 1, "role": "admin", "ver": 2,
                             "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, SECRET, "HS256")
    assert client.get("/api/admin/users", headers={"Authorization": f"Bearer {fake_admin}"}).status_code == 403


def test_deactivated_user_is_locked_out_immediately(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    assert client.patch(f"/api/admin/users/{uid}/active", headers=admin_headers, json={"is_active": False}).status_code == 200
    assert client.get("/api/receipts", headers=h).status_code == 401  # existing token stops working
    assert client.post("/api/auth/login", json={"email": "u@x.com", "password": "real-pass-12"}).status_code == 401


def test_login_does_not_reveal_which_part_was_wrong(client: TestClient, admin_headers: dict) -> None:
    make_user(client, admin_headers, "u@x.com")
    wrong_password = client.post("/api/auth/login", json={"email": "u@x.com", "password": "nope-nope"})
    unknown_email = client.post("/api/auth/login", json={"email": "who@x.com", "password": "nope-nope"})
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    # email lookup ignores case and spaces
    assert client.post("/api/auth/login", json={"email": "  U@X.COM ", "password": "real-pass-12"}).status_code == 200


def test_password_change_rules(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    url = "/api/auth/change-password"
    assert client.post(url, headers=h, json={"current_password": "wrong-one", "new_password": "brand-new-1"}).status_code == 400
    assert client.post(url, headers=h, json={"current_password": "real-pass-12", "new_password": "real-pass-12"}).status_code == 400
    assert client.post(url, headers=h, json={"current_password": "real-pass-12", "new_password": "short"}).status_code == 422
    assert client.post(url, headers=h, json={"current_password": "real-pass-12", "new_password": "x" * 129}).status_code == 422


def test_admin_account_rules(client: TestClient, admin_headers: dict) -> None:
    make_user(client, admin_headers, "u@x.com")
    dup = client.post("/api/admin/users", headers=admin_headers, json={"email": "U@X.com", "first_name": "Pat", "last_name": "Lee", "employee_code": "E-2"})
    assert dup.status_code == 409  # same email, different case
    bad = client.post("/api/admin/users", headers=admin_headers, json={"email": "not-an-email", "first_name": "Pat", "last_name": "Lee", "employee_code": "E-3"})
    assert bad.status_code == 422
    # temporary passwords are system-generated: an admin-chosen one is an unknown field
    chosen = client.post("/api/admin/users", headers=admin_headers, json={"email": "v@x.com", "temporary_password": "temp-pass-1"})
    assert chosen.status_code == 422
    # the super admin account (id 1) can't be changed through the API, not even by itself
    admin_id = 1
    assert client.patch(f"/api/admin/users/{admin_id}/active", headers=admin_headers, json={"is_active": False}).status_code == 403
    assert client.post(f"/api/admin/users/{admin_id}/reset-password", headers=admin_headers).status_code == 403
    # and admin accounts never appear in the per-user report endpoints
    assert client.get(f"/api/admin/users/{admin_id}/overview/monthly", headers=admin_headers).status_code == 404
    assert client.get(f"/api/admin/users/{admin_id}/timesheets", headers=admin_headers).status_code == 404
    # the admin can still sign in afterwards
    login(client, "admin@example.com", ADMIN_PASSWORD)


# ------------------------------------------------------------------ receipts
def test_oversized_uploads_are_rejected(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    big_jpeg = FAKE_JPEG + b"\x00" * TOO_BIG
    r = client.post("/api/receipts", headers=h, files={"file": ("big.jpg", io.BytesIO(big_jpeg), "image/jpeg")})
    assert r.status_code == 413
    assert _attach(client, h, PNG + b"\x00" * TOO_BIG).status_code == 413


def test_invalid_receipt_confirmations(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    rid = upload(client, h)["receipt_id"]
    url = f"/api/receipts/{rid}/confirm"
    assert client.post(url, headers=h, json=_confirm_body(total_cents=0)).status_code == 422
    assert client.post(url, headers=h, json=_confirm_body(line_items=[])).status_code == 422
    assert client.post(url, headers=h, json=_confirm_body(receipt_date=None)).status_code == 422
    assert client.post(url, headers=h, json=_confirm_body(receipt_date="2026-02-30")).status_code == 422
    negative = _confirm_body(line_items=[{"description": "x", "amount_cents": -1, "category": "Groceries"}])
    assert client.post(url, headers=h, json=negative).status_code == 422
    bad_category = _confirm_body(line_items=[{"description": "x", "amount_cents": 500, "category": "Crypto"}])
    assert client.post(url, headers=h, json=bad_category).status_code == 422
    blank = _confirm_body(line_items=[{"description": "", "amount_cents": 500, "category": "Groceries"}])
    assert client.post(url, headers=h, json=blank).status_code == 422
    # still unconfirmed after all of that
    assert client.get(f"/api/receipts/{rid}", headers=h).json()["status"] == "needs_review"


def test_receipt_state_rules(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    rid = upload(client, h)["receipt_id"]
    assert client.post(f"/api/receipts/{rid}/retry", headers=h).status_code == 409  # only failed receipts retry
    assert client.get("/api/receipts/9999", headers=h).status_code == 404
    assert client.delete("/api/receipts/9999", headers=h).status_code == 404
    assert client.post("/api/receipts/submit", headers=h, json={"week_start": "not-a-date"}).status_code == 422


# ------------------------------------------------------------------ timesheets
def test_screenshots_are_private_to_their_owner(client: TestClient, admin_headers: dict) -> None:
    _, alice = make_user(client, admin_headers, "alice@x.com")
    _, bob = make_user(client, admin_headers, "bob@x.com")
    aid = _attach(client, alice).json()["pending_attachments"][0]["id"]
    assert client.get(f"/api/timesheets/{SUNDAY}/attachments/{aid}", headers=bob).status_code == 404
    assert client.delete(f"/api/timesheets/{SUNDAY}/attachments/{aid}", headers=bob).status_code == 404
    assert client.get(f"/api/timesheets/{SUNDAY}/attachments/{aid}", headers=alice).status_code == 200  # untouched


def test_submitted_screenshot_cannot_be_removed(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8]))
    aid = _attach(client, h).json()["pending_attachments"][0]["id"]
    client.post(f"/api/timesheets/{SUNDAY}/submit", headers=h)
    assert client.delete(f"/api/timesheets/{SUNDAY}/attachments/{aid}", headers=h).status_code == 409


def test_screenshot_limit_per_submission(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    for i in range(10):
        assert _attach(client, h, PNG + bytes([i])).status_code == 200
    r = _attach(client, h, PNG + b"\xff")
    assert r.status_code == 400 and "At most 10" in r.json()["detail"]


def test_decisions_on_already_decided_or_missing_submissions(client: TestClient, admin_headers: dict) -> None:
    _, h = make_worker(client, admin_headers, "u@x.com")
    client.put("/api/timesheets/weekly", headers=h, json=_week([0, 8]))
    _attach(client, h)
    sub_id = client.post(f"/api/timesheets/{SUNDAY}/submit", headers=h).json()["submissions"][0]["id"]
    client.post(f"/api/admin/timesheets/{sub_id}/approve", headers=admin_headers)
    assert client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers, json={"comment": "x"}).status_code == 409
    for missing in ("9999/approve", "9999/return"):
        assert client.post(f"/api/admin/timesheets/{missing}", headers=admin_headers, json={"comment": "x"}).status_code == 404
    assert client.get("/api/admin/timesheets/9999", headers=admin_headers).status_code == 404
    assert client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers, json={}).status_code == 422
    assert client.post(f"/api/admin/timesheets/{sub_id}/return", headers=admin_headers,
                       json={"comment": "x" * 1001}).status_code == 422


def test_invalid_timesheet_input(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    too_many = {"week_start": SUNDAY.isoformat(),  # at most 70 entries a week
                "entries": [{"work_date": SUNDAY.isoformat(), "minutes": 1, "note": str(n)} for n in range(71)]}
    assert client.put("/api/timesheets/weekly", headers=h, json=too_many).status_code == 422
    assert client.put("/api/timesheets/weekly", headers=h, json=_week([-1])).status_code == 422
    long_note = _week([8], notes={0: "x" * 501})
    assert client.put("/api/timesheets/weekly", headers=h, json=long_note).status_code == 422
    assert client.put("/api/timesheets/rates", headers=h,
                      json={"hourly_rate_cents": 1_000_001, "overtime_rate_cents": None}).status_code == 422
    assert client.post("/api/timesheets/2026-09-28/submit", headers=h).status_code == 400  # a Monday
    assert client.post(f"/api/timesheets/{SUNDAY}/attachments", headers=h).status_code == 422  # no file


def test_invalid_dates_in_queries(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    for url in ("/api/overview/monthly", "/api/timesheets/weekly", "/api/reports/weekly"):
        assert client.get(url, headers=h, params={"day": "2026-13-01"}).status_code == 422
    assert client.get("/api/timesheets/not-a-date/attachments/1", headers=h).status_code == 422
