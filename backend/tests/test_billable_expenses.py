"""Expenses reimbursable or billable (Phase 3 Step 6): the employee tags a receipt when confirming,
pre-filled from the client's policy; the policy decides the billable part (categories) and the
markup; an admin may change the tag of a submitted receipt (audited); billable expenses are listed
for the client's billing period. Reimbursement and spend reports don't change."""
from dataclasses import dataclass
from datetime import date

from fastapi.testclient import TestClient

from app.policy.engine import billable_expense_cents, expense_markup_cents
from tests.conftest import FAKE_JPEG, make_user, upload
from tests.test_clients import _party
from tests.test_purchase_orders import _assign

DAY = date(2026, 10, 7)
LODGING_ONLY = {"expenses_billable": "some", "billable_expense_categories": ["Lodging"], "expense_markup_pct": "10"}


@dataclass
class _Policy:
    values: dict

    def get(self, name: str) -> object:
        return self.values[name]


def _client(client: TestClient, admin: dict, name: str, **policy) -> int:
    party = _party(client, admin, name)["id"]
    if policy:
        r = client.post(f"/api/admin/policies/parties/{party}/versions", headers=admin, json={
            "effective_from": "2026-08-01", "reason": "MSA", "changes": policy})
        assert r.status_code == 201, r.text
    return party


def _payload(day: date = DAY, bill_to: int | None = None) -> dict:
    """A hotel stay ($100 lodging + $20 shop, $12 tax): allocated 110.00 lodging, 22.00 shop."""
    return {"merchant": "Grand Hotel", "receipt_date": day.isoformat(), "subtotal_cents": 12000, "tax_cents": 1200,
            "tip_cents": 0, "total_cents": 13200, "bill_assignment_id": bill_to,
            "line_items": [{"description": "Room, 1 night", "amount_cents": 10000, "category": "Lodging"},
                           {"description": "Gift shop", "amount_cents": 2000, "category": "Shopping"}]}


def _receipt(client: TestClient, h: dict, content: bytes = FAKE_JPEG, **payload) -> tuple[int, object]:
    rid = upload(client, h, content)["receipt_id"]
    return rid, client.post(f"/api/receipts/{rid}/confirm", headers=h, json=_payload(**payload))


def _submit(client: TestClient, h: dict, day: date = DAY) -> None:
    sunday = date.fromordinal(day.toordinal() - (day.isoweekday() % 7))
    assert client.post("/api/receipts/submit", headers=h, json={"week_start": sunday.isoformat()}).status_code == 200


# ---------------------------------------------------------------- the engine
def test_the_policy_decides_the_billable_part_and_the_markup() -> None:
    items = [("Lodging", 11000), ("Shopping", 2200)]
    assert billable_expense_cents(items, _Policy({"expenses_billable": "yes"})) == 13200
    assert billable_expense_cents(items, _Policy({"expenses_billable": "no"})) == 0
    assert billable_expense_cents(items, _Policy(LODGING_ONLY)) == 11000
    assert billable_expense_cents(items, _Policy({**LODGING_ONLY, "billable_expense_categories": []})) == 0
    assert expense_markup_cents(11000, _Policy({"expense_markup_pct": "10"})) == 1100
    assert expense_markup_cents(1005, _Policy({"expense_markup_pct": "2.5"})) == 25   # 25.125 → 25
    assert expense_markup_cents(1010, _Policy({"expense_markup_pct": "2.5"})) == 25   # 25.25 → 25
    assert expense_markup_cents(1030, _Policy({"expense_markup_pct": "2.5"})) == 26   # 25.75 → 26
    assert expense_markup_cents(20, _Policy({"expense_markup_pct": "2.5"})) == 1      # 0.5 → 1, half-up
    assert expense_markup_cents(11000, _Policy({"expense_markup_pct": "0"})) == 0


# ---------------------------------------------------------------- the employee
def test_the_review_screen_gets_the_clients_rules_for_the_receipts_date(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    contoso = _client(client, admin_headers, "Contoso", **LODGING_ONLY)
    fabrikam = _client(client, admin_headers, "Fabrikam")  # default policy: expenses not billable
    a = _assign(client, admin_headers, uid, contoso)
    b = _assign(client, admin_headers, uid, fabrikam)
    _assign(client, admin_headers, uid, fabrikam, start="2026-11-01")  # not active on DAY

    r = client.get("/api/receipts/billing-options", headers=h, params={"receipt_date": DAY.isoformat()})
    assert r.status_code == 200, r.text
    assert [(o["assignment_id"], o["client_name"], o["expenses_billable"], o["billable_categories"])
            for o in r.json()] == [(a, "Contoso", "some", ["Lodging"]), (b, "Fabrikam", "no", [])]
    assert client.get("/api/receipts/billing-options", headers=h,
                      params={"receipt_date": "2026-07-01"}).json() == []


def test_a_receipt_is_reimbursable_unless_tagged_billable(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    a = _assign(client, admin_headers, uid, _client(client, admin_headers, "Contoso", **LODGING_ONLY))
    _, r = _receipt(client, h)
    assert r.status_code == 200, r.text
    assert (r.json()["expense_kind"], r.json()["bill_assignment_id"]) == ("reimbursable", None)
    _, r = _receipt(client, h, FAKE_JPEG + b"2", bill_to=a)
    assert r.status_code == 200, r.text
    assert (r.json()["expense_kind"], r.json()["bill_assignment_id"]) == ("billable", a)


def test_a_billable_tag_the_rules_dont_allow_is_refused(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    other, _ = make_user(client, admin_headers, "other@x.com")
    contoso = _client(client, admin_headers, "Contoso", **LODGING_ONLY)
    no_expenses = _assign(client, admin_headers, uid, _client(client, admin_headers, "Fabrikam"))
    meals_only = _assign(client, admin_headers, uid, _client(
        client, admin_headers, "Tailspin", expenses_billable="some", billable_expense_categories=["Meals"]))
    in_euros = _assign(client, admin_headers, uid, _client(
        client, admin_headers, "Northwind", expenses_billable="yes", currency="EUR"))
    later = _assign(client, admin_headers, uid, contoso, start="2026-11-01")
    not_mine = _assign(client, admin_headers, other, contoso)

    rid = upload(client, h)["receipt_id"]
    for bill_to, says in [(no_expenses, "doesn't pay for expenses"), (meals_only, "None of this receipt's categories"),
                          (in_euros, "billed in EUR"), (later, "isn't active on 2026-10-07"),
                          (not_mine, "this person's assignments"), (999_999, "this person's assignments")]:
        r = client.post(f"/api/receipts/{rid}/confirm", headers=h, json=_payload(bill_to=bill_to))
        assert r.status_code == 400 and says in r.json()["detail"], (bill_to, r.text)
    assert client.get(f"/api/receipts/{rid}", headers=h).json()["status"] == "needs_review"  # nothing saved


def test_the_tag_doesnt_change_reimbursement_or_spend(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    a = _assign(client, admin_headers, uid, _client(client, admin_headers, "Contoso", **LODGING_ONLY))
    _receipt(client, h)
    _receipt(client, h, FAKE_JPEG + b"2", bill_to=a)
    rep = client.get("/api/reports/weekly", headers=h, params={"day": DAY.isoformat()}).json()
    assert (rep["total_cents"], rep["receipt_count"]) == (2 * 13200, 2)  # both paid back in full


# ---------------------------------------------------------------- the admin
def test_the_admin_sees_the_billable_part_and_changes_the_tag_with_a_reason(client: TestClient,
                                                                            admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    a = _assign(client, admin_headers, uid, _client(client, admin_headers, "Contoso", **LODGING_ONLY))
    rid, _ = _receipt(client, h)
    url = f"/api/admin/users/{uid}/receipts/{rid}/billing"
    assert client.get(url, headers=admin_headers).status_code == 404  # not submitted yet: the admin can't see it
    _submit(client, h)

    got = client.get(url, headers=admin_headers).json()
    assert (got["expense_kind"], got["cost_cents"], [o["assignment_id"] for o in got["options"]]) == ("reimbursable", 0, [a])
    assert client.put(url, headers=admin_headers, json={"bill_assignment_id": a, "reason": ""}).status_code == 422

    r = client.put(url, headers=admin_headers, json={"bill_assignment_id": a, "reason": "Hotel is on the client"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert (got["expense_kind"], got["client_name"], got["cost_cents"], got["markup_pct"], got["markup_cents"],
            got["billed_cents"]) == ("billable", "Contoso", 11000, "10", 1100, 12100)
    # the same tag again records nothing
    assert client.put(url, headers=admin_headers, json={"bill_assignment_id": a, "reason": "Again"}).status_code == 200
    r = client.put(url, headers=admin_headers, json={"bill_assignment_id": None, "reason": "Client declined"})
    assert r.json()["expense_kind"] == "reimbursable"

    entries = [e for e in client.get("/api/admin/audit", headers=admin_headers).json()
               if e["action"] == "expense_tag_changed"]
    assert [(e["target_id"], e["changes"]["tag"], e["changes"]["reason"]) for e in reversed(entries)] == [
        (uid, {"from": "Reimbursable", "to": "Billable to Contoso"}, "Hotel is on the client"),
        (uid, {"from": "Billable to Contoso", "to": "Reimbursable"}, "Client declined")]


def test_the_admin_is_held_to_the_same_rules(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    b = _assign(client, admin_headers, uid, _client(client, admin_headers, "Fabrikam"))
    rid, _ = _receipt(client, h)
    _submit(client, h)
    r = client.put(f"/api/admin/users/{uid}/receipts/{rid}/billing", headers=admin_headers,
                   json={"bill_assignment_id": b, "reason": "Try"})
    assert r.status_code == 400 and "doesn't pay for expenses" in r.json()["detail"]


def test_employees_cant_use_the_admin_endpoints(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    rid, _ = _receipt(client, h)
    _submit(client, h)
    assert client.get(f"/api/admin/users/{uid}/receipts/{rid}/billing", headers=h).status_code == 403
    assert client.get("/api/admin/billable-expenses", headers=h).status_code == 403


# ---------------------------------------------------------------- the unbilled list (Step 7 builds on it)
def test_submitted_billable_expenses_are_listed_in_the_clients_period(client: TestClient, admin_headers: dict) -> None:
    uid, h = make_user(client, admin_headers, "u@x.com")
    contoso = _client(client, admin_headers, "Contoso", **LODGING_ONLY, invoice_frequency="semi_monthly")
    everything = _client(client, admin_headers, "Fabrikam", expenses_billable="yes")
    a = _assign(client, admin_headers, uid, contoso)
    b = _assign(client, admin_headers, uid, everything)
    rid, _ = _receipt(client, h, bill_to=a)
    _receipt(client, h, FAKE_JPEG + b"2", bill_to=b)
    _receipt(client, h, FAKE_JPEG + b"3")                                     # reimbursable: never listed
    assert client.get("/api/admin/billable-expenses", headers=admin_headers).json() == []  # not submitted yet
    _submit(client, h)
    _receipt(client, h, FAKE_JPEG + b"4", bill_to=a)                          # confirmed after: not submitted

    rows = client.get("/api/admin/billable-expenses", headers=admin_headers).json()
    assert [(x["client_name"], x["period_start"], x["period_end"], x["cost_cents"], x["markup_cents"], x["billed_cents"])
            for x in rows] == [("Contoso", "2026-10-01", "2026-10-15", 11000, 1100, 12100),
                               ("Fabrikam", "2026-10-01", "2026-10-31", 13200, 0, 13200)]
    [only] = client.get("/api/admin/billable-expenses", headers=admin_headers, params={"party_id": contoso}).json()
    assert (only["receipt_id"], only["user_id"], only["assignment_id"], only["currency"]) == (rid, uid, a, "USD")
