"""Advances: the employee requests, an admin approves and marks paid, admins record repayments until
the balance is zero (then it is settled). Plus admin-recorded advances, rules and permissions."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_admin, make_user

MINE = "/api/advances"
ADMIN = "/api/admin/advances"
TODAY = date.today().isoformat()
REQUEST = {"category": "Travel", "amount_cents": 50000, "reason": "Client visit to Chicago", "needed_by": None}


def _request(client: TestClient, h: dict, **change) -> dict:
    r = client.post(MINE, headers=h, json={**REQUEST, **change})
    assert r.status_code == 201, r.text
    return r.json()


def _pay(client: TestClient, admin: dict, advance_id: int, **change):
    return client.post(f"{ADMIN}/{advance_id}/paid", headers=admin,
                       json={"paid_on": TODAY, "payment_method": "Bank transfer", "payment_reference": "TX-1", **change})


def _repay(client: TestClient, admin: dict, advance_id: int, cents: int, **change):
    return client.post(f"{ADMIN}/{advance_id}/repayments", headers=admin,
                       json={"amount_cents": cents, "repaid_on": TODAY, "method": "Deducted from pay", "note": "", **change})


def test_full_lifecycle_request_approve_pay_repay_settle(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    a = _request(client, h)
    assert a["status"] == "requested" and a["balance_cents"] == 0 and a["recorded_by_admin"] is False

    assert [x["id"] for x in client.get(ADMIN, headers=admin_headers, params={"status_filter": "requested"}).json()] == [a["id"]]
    assert client.post(f"{ADMIN}/{a['id']}/approve", headers=admin_headers).json()["status"] == "approved"
    paid = _pay(client, admin_headers, a["id"]).json()
    assert paid["status"] == "paid" and paid["balance_cents"] == 50000 and paid["payment_reference"] == "TX-1"

    mine = client.get(MINE, headers=h).json()
    assert (mine["paid_cents"], mine["repaid_cents"], mine["outstanding_cents"]) == (50000, 0, 50000)
    assert [x["id"] for x in client.get(ADMIN, headers=admin_headers, params={"status_filter": "outstanding"}).json()] == [a["id"]]

    part = _repay(client, admin_headers, a["id"], 20000).json()
    assert part["status"] == "paid" and part["repaid_cents"] == 20000 and part["balance_cents"] == 30000
    done = _repay(client, admin_headers, a["id"], 30000, method="Cash", note="Final").json()
    assert done["status"] == "settled" and done["balance_cents"] == 0 and len(done["repayments"]) == 2

    mine = client.get(MINE, headers=h).json()
    assert (mine["paid_cents"], mine["repaid_cents"], mine["outstanding_cents"]) == (50000, 50000, 0)
    assert client.get(ADMIN, headers=admin_headers, params={"status_filter": "outstanding"}).json() == []
    events = {e["event"] for e in client.get("/api/admin/activity", headers=admin_headers).json()["recent"]}
    assert {"advance_requested", "advance_approved", "advance_paid", "advance_repayment_recorded"} <= events


def test_admin_records_an_advance_already_given(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    r = client.post(ADMIN, headers=admin_headers, json={
        "user_id": uid, "category": "Salary", "amount_cents": 100000, "reason": "Salary advance for October",
        "paid_on": TODAY, "payment_method": "Cash", "payment_reference": ""})
    assert r.status_code == 201 and r.json()["status"] == "paid" and r.json()["recorded_by_admin"] is True
    assert client.get(MINE, headers=h).json()["outstanding_cents"] == 100000
    assert client.get(f"/api/admin/users/{uid}/advances", headers=admin_headers).json()["outstanding_cents"] == 100000


def test_reject_needs_a_reason_and_ends_the_request(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    a = _request(client, h)
    assert client.post(f"{ADMIN}/{a['id']}/reject", headers=admin_headers, json={"comment": "  "}).status_code == 422
    r = client.post(f"{ADMIN}/{a['id']}/reject", headers=admin_headers, json={"comment": "Use the corporate card"})
    assert r.json()["status"] == "rejected" and r.json()["admin_comment"] == "Use the corporate card"
    assert client.post(f"{ADMIN}/{a['id']}/approve", headers=admin_headers).status_code == 409
    assert client.get(MINE, headers=h).json()["outstanding_cents"] == 0


def test_employee_cancels_only_undecided_requests(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    _, other = make_user(client, admin_headers, "o@x.com")
    a, b = _request(client, h), _request(client, h)
    assert client.delete(f"{MINE}/{a['id']}", headers=other).status_code == 404  # not theirs
    assert client.delete(f"{MINE}/{a['id']}", headers=h).status_code == 204
    client.post(f"{ADMIN}/{b['id']}/approve", headers=admin_headers)
    assert client.delete(f"{MINE}/{b['id']}", headers=h).status_code == 409
    assert [x["id"] for x in client.get(MINE, headers=h).json()["advances"]] == [b["id"]]


def test_steps_must_happen_in_order(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    a = _request(client, h)
    assert _pay(client, admin_headers, a["id"]).status_code == 409                # not approved yet
    assert _repay(client, admin_headers, a["id"], 100).status_code == 409         # not paid yet
    client.post(f"{ADMIN}/{a['id']}/approve", headers=admin_headers)
    _pay(client, admin_headers, a["id"])
    assert client.post(f"{ADMIN}/{a['id']}/reject", headers=admin_headers, json={"comment": "x"}).status_code == 409
    assert _repay(client, admin_headers, a["id"], 50001).status_code == 400       # more than owed
    _repay(client, admin_headers, a["id"], 50000)
    assert _repay(client, admin_headers, a["id"], 1).status_code == 409           # settled


@pytest.mark.parametrize("change", [
    {"amount_cents": 0}, {"amount_cents": -500}, {"amount_cents": 100_000_001}, {"reason": "   "},
    {"category": "Holiday"}, {"needed_by": "not-a-date"},
])
def test_bad_requests_are_rejected(client: TestClient, admin_headers: dict, change: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    assert client.post(MINE, headers=h, json={**REQUEST, **change}).status_code == 422


def test_payout_and_repayment_dates(client: TestClient, admin_headers: dict) -> None:
    _, h = make_user(client, admin_headers, "u@x.com")
    a = _request(client, h)
    client.post(f"{ADMIN}/{a['id']}/approve", headers=admin_headers)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    assert _pay(client, admin_headers, a["id"], paid_on=tomorrow).status_code == 422
    assert _pay(client, admin_headers, a["id"], payment_method="Bitcoin").status_code == 422
    _pay(client, admin_headers, a["id"])
    assert _repay(client, admin_headers, a["id"], 100, repaid_on=tomorrow).status_code == 422
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    assert _repay(client, admin_headers, a["id"], 100, repaid_on=yesterday).status_code == 400  # before paid


def test_permissions(client: TestClient, admin_headers: dict) -> None:
    admin_id, ops = make_admin(client, admin_headers, "ops@x.com")
    _, h = make_user(client, admin_headers, "u@x.com")
    a = _request(client, h)
    assert client.get(ADMIN, headers=h).status_code == 403                               # employees: no admin routes
    assert client.post(f"{ADMIN}/{a['id']}/approve", headers=h).status_code == 403
    assert client.post(f"{ADMIN}/{a['id']}/approve", headers=ops).status_code == 200      # any admin may approve
    assert client.get(MINE, headers=ops).status_code == 403                              # admins have no own advances
    assert client.post(ADMIN, headers=admin_headers, json={
        "user_id": admin_id, "category": "Salary", "amount_cents": 100, "reason": "x", "paid_on": TODAY,
        "payment_method": "Cash"}).status_code == 404                                    # only for employees
    assert client.get(ADMIN, headers=admin_headers, params={"status_filter": "nope"}).status_code == 400


def test_deleting_an_employee_removes_their_advances(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "gone@x.com")
    a = _request(client, h)
    client.post(f"{ADMIN}/{a['id']}/approve", headers=admin_headers)
    _pay(client, admin_headers, a["id"])
    _repay(client, admin_headers, a["id"], 100)
    client.patch(f"/api/admin/users/{uid}/active", headers=admin_headers, json={"is_active": False})
    assert client.request("DELETE", f"/api/admin/users/{uid}", headers=admin_headers,
                          json={"confirm_email": "gone@x.com"}).status_code == 204
    assert client.get(ADMIN, headers=admin_headers).json() == []
