"""Company isolation, both layers (Phase 1, P1-16 / P1-25).

* PostgreSQL row-level security (migration 0013, app/tenancy.py): tested with raw SQL through the
  app's own restricted login, which the ORM company filter never sees — so these prove the database
  alone keeps companies apart. They run only on PostgreSQL (SQLite has no row-level security).
* Every route that takes a record id: another company's record is "not found" (404), on reads,
  writes and file downloads. These run on both databases (on SQLite the app layer alone holds).
"""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError

from tests.conftest import ADMIN_EMAIL, TEST_DATABASE_URL, FAKE_JPEG, make_user, make_worker
from tests.test_advances import _request
from tests.test_approvals import _confirm
from tests.test_companies import acme  # noqa: F401  (fixture)
from tests.test_timesheet_approvals import _attach, _save, _submit
from tests.test_timesheets import SUNDAY

postgres_only = pytest.mark.skipif(not TEST_DATABASE_URL.startswith("postgresql"),
                                   reason="row-level security exists only on PostgreSQL")

# Tables Kalven's sample data below must have rows in, so "no other company's rows" is never vacuous.
_FILLED = ("users", "time_entries", "timesheet_submissions", "timesheet_attachments", "receipts",
           "line_items", "advances", "audit_log", "inquiries", "parties", "assignments", "policy_versions",
           "assignment_bill_rates", "party_contacts", "party_recipient_defaults", "company_internal_bcc",
           "client_emails", "purchase_orders", "purchase_order_versions", "purchase_order_assignments")


def _company_tables() -> list[str]:
    from app import models  # noqa: F401  (registers tables)
    from app.db import Base
    from app.models import CompanyOwned
    return sorted(m.class_.__tablename__ for m in Base.registry.mappers if issubclass(m.class_, CompanyOwned))


def _session(company_id: int | None = None, *, request: bool = True):
    """A session like the app's: a request session (optionally signed in to a company), or a
    system session (request=False) like the background workers'."""
    from app.db import session_factory
    from app.tenancy import mark_request, scope_to_company
    db = session_factory()()
    if request:
        mark_request(db)
    if company_id is not None:
        scope_to_company(db, company_id)
    return db


def _kalven_company_id() -> int:
    with _session(request=False) as db:
        return db.execute(text("SELECT id FROM companies WHERE slug = 'kalven'")).scalar_one()


def _kalven_data(client: TestClient, admin_headers: dict) -> dict:
    """One of everything in Kalven: a worker with a submitted timesheet (with a screenshot), a
    receipt submitted for the week, an advance request, a website inquiry, a client the worker is
    assigned to, that client's policy, a contact, default recipients, the internal BCC list, a
    draft client email and a purchase order."""
    uid, jane = make_worker(client, admin_headers, "jane@x.com")
    _save(client, jane, [0, 8, 8])
    attachment_id = _attach(client, jane).json()["pending_attachments"][0]["id"]
    submission_id = _submit(client, jane).json()["submissions"][0]["id"]
    receipt_id = _confirm(client, jane)
    client.post("/api/receipts/submit", headers=jane, json={"week_start": SUNDAY.isoformat()})
    advance_id = _request(client, jane)["id"]
    client.post("/api/inquiries", json={"kind": "contact", "topic": "Sales", "name": "Ada", "email": "ada@example.com",
                                        "subject": "Hello", "message": "Hi"})
    inquiry_id = client.get("/api/admin/inquiries", headers=admin_headers).json()[0]["id"]
    owner_id = client.get("/api/auth/me", headers=admin_headers).json()["id"]
    party_id = client.post("/api/admin/parties", headers=admin_headers,
                           json={"name": "Contoso", "type": "client"}).json()["id"]
    assignment_id = client.post("/api/admin/assignments", headers=admin_headers, json={
        "engagement_type": "w2", "user_id": uid, "party_id": party_id, "start_date": SUNDAY.isoformat()}).json()["id"]
    assert client.post(f"/api/admin/assignments/{assignment_id}/bill-rates", headers=admin_headers, json={
        "rate_cents": 7500, "effective_from": SUNDAY.isoformat(), "reason": "Contract"}).status_code == 201
    r = client.post(f"/api/admin/policies/parties/{party_id}/versions", headers=admin_headers,
                    json={"effective_from": SUNDAY.isoformat(), "reason": "Onboarding", "changes": {"payment_terms_days": 45}})
    assert r.status_code == 201, r.text
    contact = client.post(f"/api/admin/parties/{party_id}/contacts", headers=admin_headers,
                          json={"name": "Pat Lee", "email": "pat@contoso.example", "can_approve": True}).json()["id"]
    assert client.put(f"/api/admin/parties/{party_id}/recipients", headers=admin_headers,
                      json={"defaults": {"approval_request": {"to": [contact]}}}).status_code == 200
    assert client.put("/api/admin/internal-bcc", headers=admin_headers, json={"emails": [ADMIN_EMAIL]}).status_code == 200
    assert client.post(f"/api/admin/parties/{party_id}/emails", headers=admin_headers,
                       json={"message_type": "invoice_submission", "subject": "Invoice"}).status_code == 201
    r = client.post("/api/admin/purchase-orders", headers=admin_headers, json={
        "party_id": party_id, "number": "4500-1", "cap_type": "hours", "cap_minutes": 9600,
        "start_date": SUNDAY.isoformat(), "end_date": SUNDAY.isoformat(), "assignment_ids": [assignment_id]})
    assert r.status_code == 201, r.text
    return {"uid": uid, "jane": jane, "attachment": attachment_id, "submission": submission_id,
            "receipt": receipt_id, "advance": advance_id, "inquiry": inquiry_id, "owner": owner_id}


# ------------------------------------------------------------------ the database layer
@postgres_only
def test_every_company_table_has_row_level_security(client: TestClient) -> None:
    tables = _company_tables()
    with _session(request=False) as db:
        flags = {name: (rls, forced) for name, rls, forced in db.execute(text(
            "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relkind = 'r' AND relname = ANY(:tables)"), {"tables": tables})}
        policies = set(db.scalars(text("SELECT tablename FROM pg_policies WHERE policyname = 'company_isolation'")))
    assert flags == {t: (True, True) for t in tables}
    assert policies >= set(tables), f"no company_isolation policy on {sorted(set(tables) - policies)}"


@postgres_only
def test_the_app_login_cant_bypass_row_level_security(client: TestClient) -> None:
    with _session(request=False) as db:
        user, superuser, bypass = db.execute(text(
            "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
    assert (superuser, bypass) == (False, False), (
        f"the app under test connects as {user}, which skips row-level security: set APP_DB_USER in backend/.env")


@postgres_only
def test_postgres_hides_other_companies_rows_even_without_the_app_filter(
        client: TestClient, admin_headers: dict, acme: dict) -> None:
    _kalven_data(client, admin_headers)
    make_user(client, acme["owner"], "bob@acme.example")
    kalven = _kalven_company_id()
    with _session(request=False) as db:
        for table in _FILLED:
            assert db.execute(text(f"SELECT count(*) FROM {table} WHERE company_id = :c"), {"c": kalven}).scalar(), table

    # Raw SQL skips the ORM's company filter: only PostgreSQL stands between Acme and Kalven's rows.
    with _session(acme["id"]) as db:
        for table in _company_tables():
            assert db.execute(text(f"SELECT count(*) FROM {table} WHERE company_id <> :c"), {"c": acme["id"]}).scalar() == 0, table
        assert db.execute(text("SELECT count(*) FROM users")).scalar() == 2  # its owner and bob
    with _session(kalven) as db:
        assert db.execute(text("SELECT count(*) FROM users WHERE company_id = :c"), {"c": acme["id"]}).scalar() == 0


@postgres_only
def test_a_request_without_a_company_sees_no_rows(client: TestClient, admin_headers: dict) -> None:
    _kalven_data(client, admin_headers)
    with _session() as db:
        for table in _company_tables():
            assert db.execute(text(f"SELECT count(*) FROM {table}")).scalar() == 0, table


@postgres_only
def test_postgres_refuses_writes_into_another_company(client: TestClient, admin_headers: dict, acme: dict) -> None:
    jane_id, _ = make_user(client, admin_headers, "jane@x.com")
    bob_id, _ = make_user(client, acme["owner"], "bob@acme.example")
    kalven = _kalven_company_id()

    with _session(acme["id"]) as db:  # Kalven's row is invisible, so nothing is updated or deleted
        assert db.execute(text("UPDATE users SET full_name = 'Hacked' WHERE id = :id"), {"id": jane_id}).rowcount == 0
        assert db.execute(text("DELETE FROM time_entries WHERE company_id = :c"), {"c": kalven}).rowcount == 0
        db.commit()
    with pytest.raises(DatabaseError), _session(acme["id"]) as db:  # moving a row into Kalven
        db.execute(text("UPDATE users SET company_id = :c WHERE id = :id"), {"c": kalven, "id": bob_id})
        db.commit()
    with pytest.raises(DatabaseError), _session(acme["id"]) as db:  # creating a row in Kalven
        db.execute(text("INSERT INTO activity_events (company_id, user_id, event, detail, created_at) "
                        "VALUES (:c, :u, 'x', '{}', now())"), {"c": kalven, "u": bob_id})
        db.commit()

    names = {u["email"]: u["full_name"] for u in client.get("/api/admin/users", headers=admin_headers).json()}
    assert names["jane@x.com"] == "jane Test"


@postgres_only
def test_system_sessions_see_every_company(client: TestClient, admin_headers: dict, acme: dict) -> None:
    make_user(client, admin_headers, "jane@x.com")
    with _session(request=False) as db:  # the mail worker, reminders, receipt reading...
        companies = set(db.scalars(text("SELECT company_id FROM users")))
    assert companies == {_kalven_company_id(), acme["id"]}


# ------------------------------------------------------------------ every route with a record id
def test_every_route_with_an_id_hides_another_companys_records(
        client: TestClient, admin_headers: dict, acme: dict) -> None:
    k = _kalven_data(client, admin_headers)
    uid, sub, adv = k["uid"], k["submission"], k["advance"]
    a = acme["owner"]
    _, bob = make_user(client, a, "bob@acme.example")
    today = date.today().isoformat()

    admin_calls = [
        ("GET", f"/api/admin/users/{uid}/reports/weeks", None),
        ("GET", f"/api/admin/users/{uid}/receipts?week_start={SUNDAY}", None),
        ("GET", f"/api/admin/users/{uid}/receipts/{k['receipt']}/image", None),
        ("GET", f"/api/admin/users/{uid}/timesheets", None),
        ("GET", f"/api/admin/users/{uid}/timesheets/export?start={SUNDAY}&end={today}", None),
        ("GET", f"/api/admin/timesheets/{sub}/attachments/{k['attachment']}", None),
        ("POST", f"/api/admin/timesheets/{sub}/approve", None),
        ("POST", f"/api/admin/timesheets/{sub}/return", {"comment": "No"}),
        ("POST", f"/api/admin/users/{uid}/rates/reject", {"comment": "No"}),
        ("POST", f"/api/admin/advances/{adv}/approve", None),
        ("POST", f"/api/admin/advances/{adv}/reject", {"comment": "No"}),
        ("POST", f"/api/admin/advances/{adv}/paid", {"paid_on": today, "payment_method": "Cash"}),
        ("POST", f"/api/admin/advances/{adv}/repayments", {"amount_cents": 100, "repaid_on": today, "method": "Cash"}),
        ("PUT", f"/api/admin/notifications/{k['owner']}",
         {"notify_timesheets": False, "notify_expenses": False, "notify_advances": False}),
        ("PATCH", f"/api/admin/inquiries/{k['inquiry']}", {"handled": True}),
    ]
    employee_calls = [
        ("POST", f"/api/receipts/{k['receipt']}/confirm", {
            "merchant": "X", "receipt_date": today, "subtotal_cents": 1, "tax_cents": 0, "tip_cents": 0,
            "total_cents": 1, "line_items": [{"description": "X", "amount_cents": 1, "category": "Groceries"}]}),
        ("POST", f"/api/receipts/{k['receipt']}/retry", None),
        ("DELETE", f"/api/advances/{adv}", None),
        ("POST", f"/api/timesheets/submissions/{sub}/acknowledge", None),
        ("GET", f"/api/timesheets/{SUNDAY}/attachments/{k['attachment']}", None),
        ("DELETE", f"/api/timesheets/{SUNDAY}/attachments/{k['attachment']}", None),
    ]
    for headers, calls in ((a, admin_calls), (bob, employee_calls)):
        for method, url, body in calls:
            r = client.request(method, url, headers=headers, json=body)
            assert r.status_code == 404, f"{method} {url}: {r.status_code} {r.text}"

    # ...and nothing of Kalven's changed
    me = k["jane"]
    assert client.get(f"/api/admin/timesheets/{sub}", headers=admin_headers).json()["status"] == "submitted"
    assert client.get(f"/api/admin/users/{uid}/advances", headers=admin_headers).json()["advances"][0]["status"] == "requested"
    assert client.get(f"/api/receipts/{k['receipt']}", headers=me).status_code == 200
    assert client.get(f"/api/timesheets/{SUNDAY}/attachments/{k['attachment']}", headers=me).status_code == 200
    assert client.get("/api/admin/inquiries", headers=admin_headers).json()[0]["handled_at"] is None
    assert client.get(f"/api/admin/users/{uid}/receipts/{k['receipt']}/image", headers=admin_headers).content == FAKE_JPEG
