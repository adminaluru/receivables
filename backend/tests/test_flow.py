"""End-to-end API tests: access control, the agent pipeline with human review, and weekly reports."""
from datetime import date

from fastapi.testclient import TestClient

from app.llm import receipt_ai
from app.money import week_start_sunday
from tests.conftest import FAKE_JPEG, login, make_user, upload


def _confirm_payload(day: date, total: int = 1131) -> dict:
    return {
        "merchant": "Mock Mart",
        "receipt_date": day.isoformat(),
        "subtotal_cents": 1047, "tax_cents": 84, "tip_cents": 0, "total_cents": total,
        "line_items": [
            {"description": "Milk", "amount_cents": 349, "category": "Groceries"},
            {"description": "Bread", "amount_cents": 299, "category": "Groceries"},
            {"description": "Shampoo", "amount_cents": 399, "category": "Personal Care"},
        ],
    }


# ------------------------------------------------------------------ access control
def test_no_public_signup_and_auth_required(client: TestClient) -> None:
    assert client.get("/api/receipts").status_code == 401
    assert client.post("/api/admin/users", json={}).status_code == 401


def test_new_user_must_change_password_first(client: TestClient, admin_headers: dict) -> None:
    temp = client.post("/api/admin/users", headers=admin_headers, json={"email": "new@x.com", "first_name": "Pat", "last_name": "Lee", "employee_code": "E-1"}).json()["temporary_password"]
    h = login(client, "new@x.com", temp)
    r = client.get("/api/receipts", headers=h)
    assert r.status_code == 403 and "Password change" in r.json()["detail"]


def test_user_cannot_use_admin_endpoints(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "a@x.com")
    assert client.get("/api/admin/users", headers=h).status_code == 403


def test_admin_cannot_read_receipts(client: TestClient, admin_headers: dict) -> None:
    assert client.get("/api/receipts", headers=admin_headers).status_code == 403


def test_users_are_isolated(client: TestClient, admin_headers: dict) -> None:
    _, alice = make_user(client, admin_headers, "alice@x.com")
    _, bob = make_user(client, admin_headers, "bob@x.com")
    rid = upload(client, alice)["receipt_id"]
    assert client.get(f"/api/receipts/{rid}", headers=bob).status_code == 404
    assert client.get(f"/api/receipts/{rid}/image", headers=bob).status_code == 404
    assert client.post(f"/api/receipts/{rid}/confirm", headers=bob, json=_confirm_payload(date.today())).status_code == 404
    assert client.delete(f"/api/receipts/{rid}", headers=bob).status_code == 404
    assert client.get("/api/receipts", headers=bob).json() == []


# ------------------------------------------------------------------ pipeline
def test_upload_pauses_for_review_then_confirm_resumes_graph(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    rid = upload(client, h)["receipt_id"]

    r = client.get(f"/api/receipts/{rid}", headers=h).json()
    assert r["status"] == "needs_review"
    draft = r["draft"]
    assert draft["total_cents"] == 1131
    assert [li["category"] for li in draft["line_items"]] == ["Groceries", "Groceries", "Personal Care"]

    # user corrects the date and confirms
    draft["receipt_date"] = date.today().isoformat()
    r = client.post(f"/api/receipts/{rid}/confirm", headers=h, json=draft)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "confirmed" and body["draft"] is None
    assert sum(li["allocated_cents"] for li in body["line_items"]) == body["total_cents"]


def test_duplicate_upload_is_idempotent(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    first = upload(client, h)
    second = upload(client, h)
    assert second["duplicate"] is True and second["receipt_id"] == first["receipt_id"]


def test_rejects_non_images(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    r = client.post("/api/receipts", headers=h, files={"file": ("x.jpg", b"not an image", "image/jpeg")})
    assert r.status_code == 415


class _BrokenAI:
    def extract(self, image_bytes: bytes, mime_type: str):
        raise TimeoutError("model timed out")

    def categorize(self, merchant: str, item_descriptions: list[str]):
        return []


def test_ai_failure_marks_failed_and_allows_manual_entry(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    receipt_ai.set_receipt_ai(_BrokenAI())
    rid = upload(client, h)["receipt_id"]
    r = client.get(f"/api/receipts/{rid}", headers=h).json()
    assert r["status"] == "failed" and "manually" in r["error"]

    r = client.post(f"/api/receipts/{rid}/confirm", headers=h, json=_confirm_payload(date.today()))
    assert r.status_code == 200 and r.json()["status"] == "confirmed"


def test_retry_after_failure(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    receipt_ai.set_receipt_ai(_BrokenAI())
    rid = upload(client, h)["receipt_id"]
    receipt_ai.set_receipt_ai(receipt_ai.MockReceiptAI())
    assert client.post(f"/api/receipts/{rid}/retry", headers=h).status_code == 202
    assert client.get(f"/api/receipts/{rid}", headers=h).json()["status"] == "needs_review"


# ------------------------------------------------------------------ reports
def test_weekly_report_and_admin_view(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    sunday = date(2026, 10, 4)
    saturday = date(2026, 10, 10)
    next_sunday = date(2026, 10, 11)

    for content, day in [(FAKE_JPEG + b"1", sunday), (FAKE_JPEG + b"2", saturday), (FAKE_JPEG + b"3", next_sunday)]:
        rid = upload(client, h, content)["receipt_id"]
        assert client.post(f"/api/receipts/{rid}/confirm", headers=h, json=_confirm_payload(day)).status_code == 200

    rep = client.get("/api/reports/weekly", headers=h, params={"day": "2026-10-07"}).json()
    assert rep["week_start"] == "2026-10-04" and rep["week_end"] == "2026-10-10"
    assert rep["receipt_count"] == 2 and rep["total_cents"] == 2262
    assert sum(c["amount_cents"] for c in rep["by_category"]) == rep["total_cents"]
    assert [d["day"] for d in rep["by_day"]][0] == "2026-10-04" and len(rep["by_day"]) == 7
    assert rep["by_day"][0]["amount_cents"] == 1131 and rep["by_day"][6]["amount_cents"] == 1131
    assert len(rep["trend"]) == 8 and rep["trend"][-1] == {"week_start": "2026-10-04", "total_cents": 2262}

    nxt = client.get("/api/reports/weekly", headers=h, params={"day": "2026-10-11"}).json()
    assert nxt["previous_week_total_cents"] == 2262 and nxt["total_cents"] == 1131

    weeks = client.get("/api/reports/weeks", headers=h).json()
    assert [w["week_start"] for w in weeks] == ["2026-10-11", "2026-10-04"]

    admin_rep = client.get(f"/api/admin/users/{uid}/reports/weekly", headers=admin_headers,
                           params={"day": "2026-10-04"}).json()
    assert admin_rep == rep


def test_unconfirmed_receipts_not_counted(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    upload(client, h)  # left in needs_review
    rep = client.get("/api/reports/weekly", headers=h).json()
    assert rep["total_cents"] == 0 and rep["receipt_count"] == 0
    assert rep["pending_review_count"] == 1


def test_editing_date_moves_receipt_to_new_week(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    rid = upload(client, h)["receipt_id"]
    client.post(f"/api/receipts/{rid}/confirm", headers=h, json=_confirm_payload(date(2026, 10, 10)))
    r = client.post(f"/api/receipts/{rid}/confirm", headers=h, json=_confirm_payload(date(2026, 10, 11)))
    assert r.json()["week_start"] == str(week_start_sunday(date(2026, 10, 11)))
    assert len(r.json()["line_items"]) == 3  # replaced, not duplicated
