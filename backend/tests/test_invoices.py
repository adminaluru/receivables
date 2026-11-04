"""Invoices (Phase 3 Step 7a): built per client and period once it has ended (one per PO, one for
hours without a PO); only confirmed hours, each billed once; hours above a PO cap held until an
amendment, then billed on a supplementary invoice; a period not fully confirmed only with a reason;
Ready only when every check passes; numbers unique and never reused, allocated at submission;
rejected invoices back to Draft, numbered per resubmission_numbering; the second-person check."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import FAKE_JPEG, make_admin, make_worker, upload
from tests.test_clients import _party
from tests.test_purchase_orders import H, _amend, _assign, _po, _work
from tests.test_time_entries import _line, _put, _submit_and_approve

INV = "/api/admin/invoices"
SEPT = [date(2026, 9, 6), date(2026, 9, 13), date(2026, 9, 20)]  # weeks wholly in September (Mon–Fri)


def _client(client: TestClient, admin: dict, name: str, **policy) -> int:
    """A client with its legal details, billed monthly from internally approved hours."""
    party = _party(client, admin, name, legal_name=f"{name} Ltd", address=f"1 {name} Way, Springfield")["id"]
    r = client.post(f"/api/admin/policies/parties/{party}/versions", headers=admin, json={
        "effective_from": "2026-08-01", "reason": "MSA", "changes": {"require_client_approval": False, **policy}})
    assert r.status_code == 201, r.text
    return party


def _seller(client: TestClient, owner: dict, **extra) -> None:
    r = client.put("/api/company/billing", headers=owner, json={
        "legal_name": "Hourwisely Demo LLC", "address": "9 Market St, Austin TX", **extra})
    assert r.status_code == 200, r.text


def _build(client: TestClient, admin: dict, party: int, start: str = "2026-09-01", **extra):
    return client.post(f"{INV}/build", headers=admin, json={"party_id": party, "period_start": start, **extra})


def _get(client: TestClient, admin: dict, invoice: int) -> dict:
    return client.get(f"{INV}/{invoice}", headers=admin).json()


def _ready_and_submit(client: TestClient, admin: dict, invoice: int, **body) -> dict:
    r = client.post(f"{INV}/{invoice}/ready", headers=admin)
    assert r.status_code == 200, r.text
    r = client.post(f"{INV}/{invoice}/submit", headers=admin, json={"channel": "email", **body})
    assert r.status_code == 200, r.text
    return r.json()


def _setup(client: TestClient, admin: dict, **policy) -> dict:
    """Jane on Contoso at $50/h, 40 h a week for three September weeks."""
    _seller(client, admin)
    uid, h = make_worker(client, admin, "jane@x.com")
    party = _client(client, admin, "Contoso", **policy)
    a = _assign(client, admin, uid, party, rate=5000)
    for week in SEPT:
        _work(client, admin, h, a, week, 8, 8, 8, 8, 8)
    return {"uid": uid, "h": h, "party": party, "a": a}


# ---------------------------------------------------------------- building
def test_a_period_is_built_once_it_has_ended_with_one_line_per_consultant(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    uid2, h2 = make_worker(client, admin_headers, "sam@x.com")
    b = _assign(client, admin_headers, uid2, s["party"], rate=6000)
    _work(client, admin_headers, h2, b, SEPT[0], 4)

    future = (date.today().replace(day=1) + timedelta(days=40)).replace(day=1).isoformat()
    assert _build(client, admin_headers, s["party"], future).status_code == 409    # not ended
    assert _build(client, admin_headers, s["party"], "2026-09-02").status_code == 400  # not a period start

    [ready] = client.get(f"{INV}/to-build", headers=admin_headers).json()
    assert (ready["client_name"], ready["period_start"], ready["minutes"], ready["amount_cents"], ready["complete"]) == (
        "Contoso", "2026-09-01", 124 * H, 120 * 5000 + 4 * 6000, True)

    r = _build(client, admin_headers, s["party"])
    assert r.status_code == 201, r.text
    [inv] = r.json()
    assert (inv["status"], inv["display_status"], inv["total_cents"], inv["number"], inv["po_number"]) == (
        "draft", "draft", 624_000, None, "")
    got = _get(client, admin_headers, inv["id"])
    assert [(x["description"], x["minutes"], x["amount_cents"]) for x in got["lines"]] == [
        ("jane Test · Regular hours", 120 * H, 600_000), ("sam Test · Regular hours", 4 * H, 24_000)]
    assert got["events"][0]["text"] == "Built: 2 lines"
    assert client.get(f"{INV}/to-build", headers=admin_headers).json() == []  # nothing left to bill

    # Building again rebuilds the same draft: an hour is never billed twice.
    [again] = _build(client, admin_headers, s["party"]).json()
    assert again["id"] == inv["id"] and again["total_cents"] == 624_000
    assert len(client.get(INV, headers=admin_headers).json()) == 1


def test_one_person_one_day_on_two_clients_is_billed_on_two_separate_invoices(client: TestClient,
                                                                                admin_headers: dict) -> None:
    """Worked example: 4 h for client A + 4 h for client B on the same day → two invoices, each
    billing exactly its own 4 h; neither can bill the other's."""
    _seller(client, admin_headers)
    uid, h = make_worker(client, admin_headers, "jane@x.com")
    a_party, b_party = _client(client, admin_headers, "Contoso"), _client(client, admin_headers, "Litware")
    a, b = _assign(client, admin_headers, uid, a_party, rate=5000), _assign(client, admin_headers, uid, b_party, rate=6000)
    week = SEPT[0]
    assert _put(client, h, _line(1, 4, a, week=week), _line(1, 4, b, week=week), week=week).status_code == 200
    _submit_and_approve(client, admin_headers, h, week)

    [on_a] = _build(client, admin_headers, a_party).json()
    [on_b] = _build(client, admin_headers, b_party).json()
    assert on_a["id"] != on_b["id"]
    lines = {inv["client_name"]: [(x["minutes"], x["amount_cents"]) for x in _get(client, admin_headers, inv["id"])["lines"]]
             for inv in (on_a, on_b)}
    assert lines == {"Contoso": [(4 * H, 20_000)], "Litware": [(4 * H, 24_000)]}
    for inv in (on_a, on_b):
        _ready_and_submit(client, admin_headers, inv["id"])
    assert _build(client, admin_headers, a_party).status_code == 409  # nothing of either left to bill again
    assert _build(client, admin_headers, b_party).status_code == 409


def test_one_invoice_per_po_and_one_for_hours_without_a_po(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    uid2, h2 = make_worker(client, admin_headers, "sam@x.com")
    b = _assign(client, admin_headers, uid2, s["party"], rate=6000)
    _work(client, admin_headers, h2, b, SEPT[0], 8)
    assert _po(client, admin_headers, s["party"], [s["a"]]).status_code == 201

    built = _build(client, admin_headers, s["party"]).json()
    assert sorted((i["po_number"], i["total_cents"]) for i in built) == [("", 48_000), ("4500-1", 600_000)]


def test_hours_above_the_cap_are_held_then_billed_on_a_supplementary_invoice(client: TestClient,
                                                                             admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    po = _po(client, admin_headers, s["party"], [s["a"]], cap_minutes=100 * H).json()["id"]
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert (inv["total_cents"], inv["held_cents"]) == (500_000, 100_000)
    lines = _get(client, admin_headers, inv["id"])["lines"]
    assert [(x["minutes"], x["held"]) for x in lines] == [(100 * H, False), (20 * H, True)]
    assert "held: above PO cap" in lines[1]["description"]
    _ready_and_submit(client, admin_headers, inv["id"])

    assert _amend(client, admin_headers, po, cap_minutes=120 * H).status_code == 201
    [extra] = _build(client, admin_headers, s["party"]).json()
    assert (extra["supplements_invoice_id"], extra["total_cents"], extra["held_cents"]) == (inv["id"], 100_000, 0)
    assert _get(client, admin_headers, extra["id"])["events"][0]["text"].startswith("Supplementary invoice built")


def test_a_period_not_fully_confirmed_needs_a_reason(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, require_client_approval=True)
    [row] = client.get(f"{INV}/to-build", headers=admin_headers).json()
    assert row["complete"] is False and row["missing"] == ["15 days waiting for the client's approval"]
    assert row["minutes"] == 0  # nothing confirmed yet

    r = _build(client, admin_headers, s["party"])
    assert r.status_code == 409 and "waiting for the client's approval" in r.json()["detail"]
    assert _build(client, admin_headers, s["party"], partial=True).status_code == 400  # no reason
    r = _build(client, admin_headers, s["party"], partial=True, reason="Client asked for it")
    assert r.status_code == 409 and "Nothing in this period" in r.json()["detail"]  # and nothing is confirmed


def test_unapproved_hours_make_a_period_partial(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    assert _put(client, s["h"], _line(1, 8, s["a"], week=date(2026, 9, 27)), week=date(2026, 9, 27)).status_code == 200
    r = _build(client, admin_headers, s["party"])
    assert r.status_code == 409 and "1 day with hours not approved yet" in r.json()["detail"]
    r = _build(client, admin_headers, s["party"], partial=True, reason="Month-end cut-off")
    assert r.status_code == 201, r.text
    [inv] = r.json()
    assert (inv["partial"], inv["partial_reason"], inv["total_cents"]) == (True, "Month-end cut-off", 600_000)
    [entry] = [e for e in client.get("/api/admin/audit", headers=admin_headers).json() if e["action"] == "invoice_built"]
    assert entry["changes"]["partial"] == "Month-end cut-off"


# ---------------------------------------------------------------- checks before Ready
def test_ready_needs_every_check_to_pass(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, tax_applicable=True)
    client.put("/api/company/billing", headers=admin_headers, json={"legal_name": "", "address": ""})
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert inv["display_status"] == "blocked"
    assert inv["problems"] == ["Tax applies to this client: tax isn't supported yet",
                               "Add your company's legal name and address (Company page)"]
    r = client.post(f"{INV}/{inv['id']}/ready", headers=admin_headers)
    assert r.status_code == 409 and "tax isn't supported yet" in r.json()["detail"]


def test_hours_approved_after_the_build_block_ready_until_it_is_rebuilt(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    [inv] = _build(client, admin_headers, s["party"]).json()
    _work(client, admin_headers, s["h"], s["a"], date(2026, 8, 30), 0, 8)  # Mon Aug 31 off, Tue Sep 1: 8 h
    got = _get(client, admin_headers, inv["id"])
    assert got["problems"] == ["More confirmed hours or expenses are waiting: rebuild the invoice to include them"]
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert (inv["total_cents"], inv["problems"]) == (640_000, [])


def test_an_unresolved_po_rate_difference_blocks_ready(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    _po(client, admin_headers, s["party"], [s["a"]], rate_cents=5500)
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert any("PO 4500-1: The PO says $55.00/h" in p for p in inv["problems"])


# ---------------------------------------------------------------- submission and numbers
def test_submission_numbers_dates_and_copies_the_details(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, payment_terms_days=15)
    [inv] = _build(client, admin_headers, s["party"]).json()
    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers, json={"channel": "email"})
    assert r.status_code == 409  # a draft, not Ready
    got = _ready_and_submit(client, admin_headers, inv["id"])
    today = date.today()
    assert (got["status"], got["number"], got["invoice_date"], got["due_date"]) == (
        "submitted", f"INV-{today.year}-1", today.isoformat(), (today + timedelta(days=15)).isoformat())
    [sub] = got["submissions"]
    assert (sub["attempt"], sub["number"], sub["channel"], sub["outcome"]) == (1, f"INV-{today.year}-1", "email", "")
    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers, json={"channel": "email"})
    assert r.status_code == 409  # only once

    assert client.post(f"{INV}/{inv['id']}/accept", headers=admin_headers).json()["status"] == "accepted"
    assert [e["action"] for e in client.get("/api/admin/audit", headers=admin_headers).json()
            if e["action"].startswith("invoice_")][:3] == ["invoice_accepted", "invoice_submitted", "invoice_ready"]


def test_a_portal_submission_needs_its_reference(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    [inv] = _build(client, admin_headers, s["party"]).json()
    client.post(f"{INV}/{inv['id']}/ready", headers=admin_headers)
    assert client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers, json={"channel": "portal"}).status_code == 400
    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers, json={"channel": "portal", "reference": "BL-77"})
    assert r.json()["submissions"][0]["reference"] == "BL-77"


def test_rejected_keeps_its_number_by_default(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    [inv] = _build(client, admin_headers, s["party"]).json()
    first = _ready_and_submit(client, admin_headers, inv["id"])["number"]
    r = client.post(f"{INV}/{inv['id']}/reject", headers=admin_headers, json={"reason": "Wrong PO"})
    assert (r.json()["status"], r.json()["number"], r.json()["invoice_date"]) == ("draft", first, None)
    again = _ready_and_submit(client, admin_headers, inv["id"])
    assert again["number"] == first
    assert [(x["attempt"], x["number"], x["outcome"], x["number_voided"]) for x in again["submissions"]] == [
        (1, first, "rejected", False), (2, first, "", False)]


def test_rejected_gets_a_new_number_when_the_policy_says_so(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, resubmission_numbering="new")
    [inv] = _build(client, admin_headers, s["party"]).json()
    first = _ready_and_submit(client, admin_headers, inv["id"])["number"]
    r = client.post(f"{INV}/{inv['id']}/reject", headers=admin_headers, json={"reason": "Wrong PO"})
    assert r.json()["number"] is None
    again = _ready_and_submit(client, admin_headers, inv["id"])
    year = date.today().year
    assert (first, again["number"]) == (f"INV-{year}-1", f"INV-{year}-2")
    assert [(x["number"], x["number_voided"]) for x in again["submissions"]] == [(first, True), (again["number"], False)]


def test_numbers_follow_the_format_and_are_unique_under_concurrent_submissions(client: TestClient,
                                                                               admin_headers: dict) -> None:
    r = client.post("/api/admin/policies/company/versions", headers=admin_headers, json={
        "effective_from": "2026-01-01", "reason": "Format", "changes": {"invoice_number_format": "HW-{YYYY}-{seq:4}"}})
    assert r.status_code == 201, r.text
    _seller(client, admin_headers)
    ids = []
    for i in range(4):
        uid, h = make_worker(client, admin_headers, f"w{i}@x.com")
        party = _client(client, admin_headers, f"Client{i}")
        a = _assign(client, admin_headers, uid, party)
        _work(client, admin_headers, h, a, SEPT[0], 8)
        [inv] = _build(client, admin_headers, party).json()
        assert client.post(f"{INV}/{inv['id']}/ready", headers=admin_headers).status_code == 200
        ids.append(inv["id"])

    def submit(invoice_id: int) -> str:
        r = client.post(f"{INV}/{invoice_id}/submit", headers=admin_headers, json={"channel": "email"})
        assert r.status_code == 200, r.text
        return r.json()["number"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        numbers = list(pool.map(submit, ids))
    year = date.today().year
    assert sorted(numbers) == [f"HW-{year}-000{n}" for n in range(1, 5)]


def test_a_voided_draft_frees_its_hours(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert client.post(f"{INV}/{inv['id']}/void", headers=admin_headers, json={"reason": "x"}).status_code == 422
    r = client.post(f"{INV}/{inv['id']}/void", headers=admin_headers, json={"reason": "Start over"})
    assert r.json()["display_status"] == "void"
    [again] = _build(client, admin_headers, s["party"]).json()
    assert again["id"] != inv["id"] and again["supplements_invoice_id"] is None and again["total_cents"] == 600_000


# ---------------------------------------------------------------- the second-person check
def test_with_the_second_person_check_the_builder_cant_submit(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    r = client.put("/api/company/billing", headers=admin_headers, json={
        "legal_name": "Hourwisely Demo LLC", "address": "9 Market St", "second_person_check": True})
    assert r.status_code == 409  # the owner is the only admin
    _, other = make_admin(client, admin_headers, "checker@x.com")
    _seller(client, admin_headers, second_person_check=True)

    [inv] = _build(client, admin_headers, s["party"]).json()
    client.post(f"{INV}/{inv['id']}/ready", headers=admin_headers)
    r = client.post(f"{INV}/{inv['id']}/submit", headers=admin_headers, json={"channel": "email"})
    assert r.status_code == 409 and "Second-person check" in r.json()["detail"]
    r = client.post(f"{INV}/{inv['id']}/submit", headers=other, json={"channel": "email"})
    assert r.status_code == 200 and r.json()["submissions"][0]["submitted_by_email"] == "checker@x.com"


# ---------------------------------------------------------------- computed states
def test_overdue_and_expired_are_computed(client: TestClient, admin_headers: dict) -> None:
    from app import db
    s = _setup(client, admin_headers, submission_window_days=5, missed_window_effect="void")
    [inv] = _build(client, admin_headers, s["party"]).json()
    assert inv["display_status"] == "expired" and inv["submission_deadline"] == "2026-10-05"
    assert any("has expired" in p for p in inv["problems"])

    s2 = _client(client, admin_headers, "Fabrikam")
    a = _assign(client, admin_headers, s["uid"], s2)
    _work(client, admin_headers, s["h"], a, date(2026, 8, 30), 0, 4)
    [other] = _build(client, admin_headers, s2).json()
    _ready_and_submit(client, admin_headers, other["id"])
    with db.admin_engine() as engine, engine.begin() as conn:
        conn.execute(text("UPDATE invoices SET due_date = :d WHERE id = :id"),
                     {"d": date.today() - timedelta(days=1), "id": other["id"]})
    assert _get(client, admin_headers, other["id"])["display_status"] == "overdue"


# ---------------------------------------------------------------- expenses on invoices
def test_billable_expenses_go_on_the_invoice_with_their_receipt(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers, expenses_billable="yes", expense_markup_pct="10")
    rid = upload(client, s["h"], FAKE_JPEG + b"x")["receipt_id"]
    r = client.post(f"/api/receipts/{rid}/confirm", headers=s["h"], json={
        "merchant": "Grand Hotel", "receipt_date": "2026-09-15", "subtotal_cents": 10000, "tax_cents": 0, "tip_cents": 0,
        "total_cents": 10000, "bill_assignment_id": s["a"],
        "line_items": [{"description": "Room", "amount_cents": 10000, "category": "Lodging"}]})
    assert r.status_code == 200, r.text
    assert client.post("/api/receipts/submit", headers=s["h"], json={"week_start": "2026-09-13"}).status_code == 200

    [inv] = _build(client, admin_headers, s["party"]).json()
    assert inv["total_cents"] == 600_000 + 11_000
    [line] = [x for x in _get(client, admin_headers, inv["id"])["lines"] if x["kind"] == "expense"]
    assert (line["receipt_id"], line["cost_cents"], line["markup_pct"], line["amount_cents"]) == (rid, 10000, "10", 11000)
    assert client.get(f"{INV}/{inv['id']}/lines/{line['id']}/receipt", headers=admin_headers).status_code == 200
    # On an invoice, the expense's tag is locked.
    r = client.put(f"/api/admin/users/{s['uid']}/receipts/{rid}/billing", headers=admin_headers,
                   json={"bill_assignment_id": None, "reason": "Too late"})
    assert r.status_code == 409
    assert client.get("/api/admin/billable-expenses", headers=admin_headers).json() == []


def test_employees_cant_reach_invoices(client: TestClient, admin_headers: dict) -> None:
    s = _setup(client, admin_headers)
    assert client.get(INV, headers=s["h"]).status_code == 403
    assert client.get("/api/company/billing", headers=s["h"]).status_code == 403
