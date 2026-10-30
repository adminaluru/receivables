"""Purchase orders (Phase 3 Step 4): one cap shared by the PO's assignments, used up in date order by
approved hours; what lies beyond it is held (or blocked) until an amendment, but approval for pay
always goes ahead. Amendments are immutable versions, never below what is used; POs of one
assignment never overlap; numbers are unique per client; terms and rate mismatches are flagged
until a person resolves them (audited); the document is a PDF."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from tests.conftest import make_user, make_worker
from tests.test_clients import _party
from tests.test_time_entries import _line, _put, _submit_and_approve
from tests.test_timesheets import SUNDAY

POS = "/api/admin/purchase-orders"
H = 60
WEEKS = [SUNDAY - timedelta(days=7 * k) for k in range(5, -1, -1)]  # six past weeks, oldest first
PDF = b"%PDF-1.4\n%sample\n"


def _client(client: TestClient, admin: dict, name: str, **policy) -> int:
    """A client whose internally approved hours are billed as they are (no client approval step),
    so these tests see PO usage straight from approved timesheets."""
    party = _party(client, admin, name)["id"]
    r = client.post(f"/api/admin/policies/parties/{party}/versions", headers=admin, json={
        "effective_from": "2026-08-01", "reason": "MSA", "changes": {"require_client_approval": False, **policy}})
    assert r.status_code == 201, r.text
    return party


def _assign(client: TestClient, admin: dict, uid: int, party: int, rate: int = 5000, start: str = "2026-08-01") -> int:
    r = client.post("/api/admin/assignments", headers=admin,
                    json={"engagement_type": "w2", "user_id": uid, "party_id": party, "start_date": start})
    assert r.status_code == 201, r.text
    a = r.json()["id"]
    assert client.post(f"/api/admin/assignments/{a}/bill-rates", headers=admin,
                       json={"rate_cents": rate, "effective_from": start, "reason": "Contract"}).status_code == 201
    return a


def _po(client: TestClient, admin: dict, party: int, assignments: list[int], number: str = "4500-1", **terms):
    body = {"party_id": party, "number": number, "cap_type": "hours", "cap_minutes": 160 * H,
            "start_date": "2026-08-01", "end_date": "2026-12-31", "assignment_ids": assignments, **terms}
    return client.post(POS, headers=admin, json=body)


def _work(client: TestClient, admin: dict, h: dict, assignment: int, week: date, *day_hours: float) -> dict:
    """Hours Monday onwards in `week`, submitted and approved."""
    lines = [_line(day + 1, hours, assignment, week=week) for day, hours in enumerate(day_hours) if hours]
    assert _put(client, h, *lines, week=week).status_code == 200
    return _submit_and_approve(client, admin, h, week)


def _amend(client: TestClient, admin: dict, po: int, **body):
    return client.post(f"{POS}/{po}/amendments", headers=admin,
                       json={"end_date": "2026-12-31", "reason": "Amendment", **body})


def _audit(client: TestClient, admin: dict, action: str) -> list[dict]:
    return [e for e in client.get("/api/admin/audit", headers=admin).json() if e["action"] == action]


# ---------------------------------------------------------------- the worked example
def test_162_hours_against_a_160_hour_cap_hold_2_until_the_po_is_amended(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    party = _client(client, admin_headers, "Contoso")
    a = _assign(client, admin_headers, uid, party, rate=5000)
    po = _po(client, admin_headers, party, [a]).json()["id"]
    for week in WEEKS[:4]:
        _work(client, admin_headers, h, a, week, 8, 8, 8, 8, 8)
    _work(client, admin_headers, h, a, WEEKS[4], 2)

    got = client.get(f"{POS}/{po}", headers=admin_headers).json()
    assert (got["used_minutes"], got["over_minutes"], got["over_label"]) == (160 * H, 2 * H, "held")
    assert (got["used_cents"], got["over_cents"]) == (800_000, 10_000)  # $8,000.00 used, $100.00 held
    assert got["over_days"] == [{"work_date": (WEEKS[4] + timedelta(days=1)).isoformat(), "assignment_id": a,
                                 "user_name": "u Test", "minutes": 2 * H, "cents": 10_000}]

    r = _amend(client, admin_headers, po, cap_minutes=162 * H, reason="Amendment 1: +2 h")
    assert r.status_code == 201, r.text
    assert (r.json()["version"], r.json()["used_minutes"], r.json()["over_minutes"]) == (2, 162 * H, 0)
    assert [v["version"] for v in r.json()["versions"]] == [2, 1]  # history, newest first
    [entry] = _audit(client, admin_headers, "po_amended")
    assert entry["changes"]["cap_minutes"] == {"from": 160 * H, "to": 162 * H} and entry["changes"]["reduced"] == []


# ---------------------------------------------------------------- block never stops pay
def test_approval_for_pay_always_succeeds_beyond_a_blocked_cap(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    party = _client(client, admin_headers, "Contoso", overrun_behavior="block")
    a = _assign(client, admin_headers, uid, party)
    po = _po(client, admin_headers, party, [a], cap_minutes=40 * H).json()["id"]
    first = _work(client, admin_headers, h, a, WEEKS[0], 8, 8, 8, 8, 8)
    assert client.get(f"/api/admin/timesheets/{first['id']}", headers=admin_headers).json()["po_warnings"] == []

    week = WEEKS[1]
    assert _put(client, h, _line(1, 8, a, week=week), week=week).status_code == 200
    from tests.test_timesheet_approvals import _attach
    _attach(client, h, week=week)
    sub = client.post(f"/api/timesheets/{week}/submit", headers=h).json()["submissions"][-1]
    [warning] = client.get(f"/api/admin/timesheets/{sub['id']}", headers=admin_headers).json()["po_warnings"]
    assert "PO 4500-1 (Contoso): 8 h" in warning and "can't be client-confirmed or invoiced" in warning

    r = client.post(f"/api/admin/timesheets/{sub['id']}/approve", headers=admin_headers)
    assert r.status_code == 200, r.text  # pay is never stopped by a PO
    assert r.json()["status"] == "approved" and r.json()["po_warnings"] == [warning]
    got = client.get(f"{POS}/{po}", headers=admin_headers).json()
    assert (got["used_minutes"], got["over_minutes"], got["over_label"]) == (40 * H, 8 * H, "blocked")


# ---------------------------------------------------------------- the shared cap
def test_one_cap_is_shared_in_date_order_and_a_day_can_split(client: TestClient, admin_headers: dict) -> None:
    party = _client(client, admin_headers, "Contoso")
    first_uid, first = make_worker(client, admin_headers, "a@x.com")
    second_uid, second = make_worker(client, admin_headers, "b@x.com")
    a = _assign(client, admin_headers, first_uid, party)
    b = _assign(client, admin_headers, second_uid, party)
    po = _po(client, admin_headers, party, [a, b], cap_minutes=20 * H).json()["id"]
    _work(client, admin_headers, second, b, WEEKS[0], 8)       # Monday
    _work(client, admin_headers, first, a, WEEKS[0], 8, 8)     # Monday (same day: a before b), Tuesday
    got = client.get(f"{POS}/{po}", headers=admin_headers).json()
    by = {x["assignment_id"]: (x["used_minutes"], x["over_minutes"]) for x in got["assignments"]}
    # Monday: a 8 h, b 8 h (16); Tuesday: a 4 of 8 fit
    assert by == {a: (12 * H, 4 * H), b: (8 * H, 0)}
    assert [(d["work_date"], d["minutes"]) for d in got["over_days"]] == [((WEEKS[0] + timedelta(days=2)).isoformat(), 4 * H)]


def test_an_amount_cap_counts_labour_at_invoice_amounts_with_overtime(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_worker(client, admin_headers, "u@x.com")
    party = _client(client, admin_headers, "Contoso")
    a = _assign(client, admin_headers, uid, party, rate=5000)
    po = _po(client, admin_headers, party, [a], cap_type="amount", cap_minutes=None, cap_cents=210_000).json()["id"]
    _work(client, admin_headers, h, a, WEEKS[0], 10, 10, 10, 10, 4)  # 44 h: 40 regular + 4 overtime at 1.5×
    got = client.get(f"{POS}/{po}", headers=admin_headers).json()
    # $2,000 regular + $300 overtime = $2,300 against a $2,100 cap: $100 of overtime fits (80 min)
    assert (got["used_cents"], got["over_cents"]) == (210_000, 20_000)
    assert (got["used_minutes"], got["over_minutes"]) == (40 * H + 80, 160)


# ---------------------------------------------------------------- amendments
def test_amendments_are_immutable_versions_never_below_what_is_used(client: TestClient, admin_headers: dict) -> None:
    from app.db import admin_engine
    uid, h = make_worker(client, admin_headers, "u@x.com")
    party = _client(client, admin_headers, "Contoso")
    a = _assign(client, admin_headers, uid, party)
    po = _po(client, admin_headers, party, [a], cap_minutes=100 * H).json()["id"]
    _work(client, admin_headers, h, a, WEEKS[3], 8, 8, 8, 8, 8)  # 40 h, the last on WEEKS[3] Friday

    assert _amend(client, admin_headers, po, cap_minutes=100 * H).status_code == 400  # nothing changed
    r = _amend(client, admin_headers, po, cap_minutes=39 * H)
    assert r.status_code == 400 and "can't go below" in r.json()["detail"]
    r = _amend(client, admin_headers, po, cap_minutes=100 * H, end_date=(WEEKS[3] + timedelta(days=3)).isoformat())
    assert r.status_code == 400 and "approved hours on this PO after" in r.json()["detail"]
    r = _amend(client, admin_headers, po, cap_minutes=40 * H, end_date=(WEEKS[3] + timedelta(days=5)).isoformat(),
               reason="Scope reduced")
    assert r.status_code == 201, r.text
    assert (r.json()["cap_minutes"], r.json()["over_minutes"]) == (40 * H, 0)
    [entry] = _audit(client, admin_headers, "po_amended")
    assert entry["changes"]["reduced"] == ["cap_minutes", "end_date"]

    for sql in ("UPDATE purchase_order_versions SET reason = 'edited'", "DELETE FROM purchase_order_versions"):
        with pytest.raises(DatabaseError, match="append-only"), admin_engine() as engine, engine.begin() as conn:
            conn.execute(text(sql))

    client.post(f"{POS}/{po}/status", headers=admin_headers, json={"status": "closed"})
    assert _amend(client, admin_headers, po, cap_minutes=50 * H).status_code == 409


# ---------------------------------------------------------------- numbers, assignments, overlaps
def test_numbers_are_unique_per_client_and_pos_of_one_assignment_never_overlap(client: TestClient,
                                                                                 admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    contoso = _client(client, admin_headers, "Contoso")
    fabrikam = _client(client, admin_headers, "Fabrikam")
    a = _assign(client, admin_headers, uid, contoso)
    b = _assign(client, admin_headers, uid, fabrikam)
    assert _po(client, admin_headers, contoso, [a], end_date="2026-09-30").status_code == 201
    assert _po(client, admin_headers, contoso, [], number="4500-1 ".upper()).status_code == 409   # same client
    assert _po(client, admin_headers, fabrikam, [b]).status_code == 201                           # another client
    r = _po(client, admin_headers, contoso, [b], number="4500-2")
    assert r.status_code == 400 and "billed to the PO's client" in r.json()["detail"]
    r = _po(client, admin_headers, contoso, [a], number="4500-2", start_date="2026-09-15")
    assert r.status_code == 409 and "can't overlap" in r.json()["detail"]
    later = _po(client, admin_headers, contoso, [a], number="4500-2", start_date="2026-10-01")
    assert later.status_code == 201, later.text
    first = next(p for p in client.get(POS, headers=admin_headers).json() if p["number"] == "4500-1")
    r = _amend(client, admin_headers, first["id"], cap_minutes=160 * H, end_date="2026-10-15")  # into 4500-2
    assert r.status_code == 409


# ---------------------------------------------------------------- mismatch flags
def test_terms_and_rate_mismatches_are_flagged_until_resolved(client: TestClient, admin_headers: dict) -> None:
    uid, _ = make_user(client, admin_headers, "u@x.com")
    party = _client(client, admin_headers, "Contoso")
    a = _assign(client, admin_headers, uid, party, rate=5000)
    r = _po(client, admin_headers, party, [a], net_terms_days=45, rate_cents=6000)  # policy: Net 30
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["open_flags"] == 2
    assert {(f["kind"], f["po_value"], f["other_value"], f["resolved"]) for f in po["flags"]} == {
        ("terms", 45, 30, False), ("rate", 6000, 5000, False)}

    resolve = {"kind": "terms", "note": "Client confirmed Net 30 by email"}
    r = client.post(f"{POS}/{po['id']}/flags/resolve", headers=admin_headers, json=resolve)
    assert r.status_code == 200 and r.json()["open_flags"] == 1
    [entry] = _audit(client, admin_headers, "po_flag_resolved")
    assert entry["changes"]["note"] == "Client confirmed Net 30 by email"
    assert client.post(f"{POS}/{po['id']}/flags/resolve", headers=admin_headers, json=resolve).status_code == 400

    # the PO's terms change: the old resolution no longer covers it
    r = _amend(client, admin_headers, po["id"], cap_minutes=160 * H, net_terms_days=60)
    assert r.status_code == 201 and r.json()["open_flags"] == 2
    r = client.post(f"{POS}/{po['id']}/flags/resolve", headers=admin_headers,
                    json={"kind": "rate", "assignment_id": a, "note": "PO rate is a typo"})
    assert r.status_code == 200 and r.json()["open_flags"] == 1


# ---------------------------------------------------------------- documents and access
def test_the_po_document_is_a_pdf_one_per_version(client: TestClient, admin_headers: dict) -> None:
    from tests.test_timesheet_approvals import PNG
    _, worker = make_user(client, admin_headers, "u@x.com")
    party = _client(client, admin_headers, "Contoso")
    po = _po(client, admin_headers, party, []).json()["id"]
    url = f"{POS}/{po}/versions/1/document"
    assert client.post(url, headers=admin_headers, files={"file": ("po.png", PNG, "image/png")}).status_code == 415
    r = client.post(url, headers=admin_headers, files={"file": ("po.pdf", PDF, "application/pdf")})
    assert r.status_code == 201 and r.json()["versions"][0]["has_document"] is True
    assert client.post(url, headers=admin_headers, files={"file": ("po.pdf", PDF, "application/pdf")}).status_code == 409
    assert client.get(url, headers=admin_headers).content == PDF
    assert client.post(f"{POS}/{po}/versions/9/document", headers=admin_headers,
                       files={"file": ("po.pdf", PDF, "application/pdf")}).status_code == 404
    assert client.get(POS, headers=worker).status_code == 403
    assert client.get(url, headers=worker).status_code == 403
