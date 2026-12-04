"""Company isolation, swept over EVERY API route (P1-25).

Northwind's owner, admin and an employee (seed data) aim at Bluepeak's records — by id in the path, in
the request body and in the query string — and read every list. Nothing of Bluepeak (or Kalven) may come
back or change, and every count and total must be exactly the acting company's own. On PostgreSQL the
app runs as the restricted APP_DB_USER login, so the app's company scoping and row-level security are
both in force (test_row_level_security.py checks RLS on its own, in raw SQL).

The route list comes from the app itself: a new route fails test_every_route_is_classified until it is
added below (swept by id, read as a list, or marked as touching only the caller's own data).
"""
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from tests.conftest import ADMIN_EMAIL, login

ID_PARAM = re.compile(r"\{(\w+_id)\}")

# GET routes without ids: read by every actor, checked for anything not theirs.
LIST_ROUTES = {
    "/api/auth/me", "/api/receipts", "/api/reports/weeks", "/api/reports/weekly", "/api/timesheets/weekly",
    "/api/timesheets/history", "/api/timesheets/returned", "/api/timesheets/rates", "/api/overview/monthly",
    "/api/profile", "/api/advances", "/api/feed", "/api/admin/users", "/api/admin/admins", "/api/admin/audit",
    "/api/admin/audit/new-admins", "/api/admin/timesheets", "/api/admin/rate-requests", "/api/admin/advances",
    "/api/admin/notifications", "/api/admin/inquiries", "/api/admin/pending", "/api/admin/activity",
    "/api/company/settings", "/api/company/logo", "/api/admin/parties", "/api/admin/assignments",
    "/api/admin/policies/fields", "/api/admin/policies/scopes", "/api/admin/policies/company",
    "/api/me/assignments", "/api/admin/time-entries/unassigned", "/api/admin/internal-bcc",
    "/api/admin/purchase-orders", "/api/admin/client-approvals", "/api/admin/client-approvals/to-request",
    "/api/receipts/billing-options", "/api/admin/billable-expenses", "/api/admin/invoices",
    "/api/admin/invoices/to-build", "/api/company/billing", "/api/admin/payments", "/api/admin/aging/receivables",
    "/api/admin/aging/unbilled", "/api/admin/agent-proposals", "/api/admin/agent-proposals/notes",
    "/api/company/agents",
}
# Routes that take another record's id in the BODY or QUERY (swept like path ids).
BODY_OR_QUERY_ID = {("POST", "/api/admin/advances"), ("GET", "/api/admin/advances"),
                    ("POST", "/api/admin/parties"), ("POST", "/api/admin/assignments"),
                    ("POST", "/api/admin/purchase-orders"), ("POST", "/api/admin/client-approvals"),
                    ("POST", "/api/admin/invoices/build"), ("POST", "/api/admin/payments")}
# Routes that act only on the caller's own account or company, with no other record's id anywhere.
OWN_DATA = {
    ("POST", "/api/auth/login"), ("POST", "/api/auth/change-password"), ("POST", "/api/receipts"),
    ("POST", "/api/receipts/submit"), ("PUT", "/api/timesheets/weekly"), ("PUT", "/api/timesheets/rates"),
    ("DELETE", "/api/timesheets/rates/request"), ("POST", "/api/timesheets/{week_start}/attachments"),
    ("POST", "/api/timesheets/{week_start}/submit"), ("PUT", "/api/profile/contact"), ("POST", "/api/advances"),
    # Emails are unique across companies by design (one email = one account), so creating an account
    # with another company's email answers 409 — that is the only cross-company signal, and it is intended.
    ("POST", "/api/admin/users"), ("POST", "/api/admin/admins"),
    ("PUT", "/api/company/settings"), ("POST", "/api/company/logo"), ("DELETE", "/api/company/logo"),
    ("POST", "/api/inquiries"), ("GET", "/api/health"),
    ("GET", "/api/meta"),  # the demo or not, and its reset time: no company data, no sign-in
    ("POST", "/api/leads"),  # landing-page leads: platform-level, no company at all
    ("POST", "/api/admin/policies/company/versions"),  # the caller's own company level
    ("POST", "/api/admin/policies/company/preview"),
    # The caller's own company: staff accounts only (another company's account is "not an account of yours").
    ("PUT", "/api/admin/internal-bcc"), ("PUT", "/api/company/billing"),
    ("PUT", "/api/company/billing/bank"), ("POST", "/api/company/billing/bank/remove"),
    ("POST", "/api/admin/profile-clients/preview"), ("POST", "/api/admin/profile-clients/confirm"),
    # The bulk import names clients and people, never ids; another company's are "not found"
    # (test_bulk_import.py::test_another_companys_clients_and_people_are_never_found).
    ("GET", "/api/admin/import/template"), ("POST", "/api/admin/import/preview"), ("POST", "/api/admin/import/confirm"),
    # The caller's own company's reminder times (test_reminder_times.py::test_a_company_only_ever_changes_its_own_reminder_times).
    ("GET", "/api/admin/reminder-times"), ("PUT", "/api/admin/reminder-times"),
    # The caller's own company's agents: stop and restart name an agent, never a record or company.
    ("POST", "/api/company/agents/stop"), ("POST", "/api/company/agents/restart"),
    # The one-click approval page: no sign-in; the link's random token is the only key (unknown → 404).
    ("GET", "/api/public/approvals/{token}"), ("POST", "/api/public/approvals/{token}/approve"),
    ("POST", "/api/public/approvals/{token}/request-changes"),
}
# The platform pages (P7-06a): no company sign-in works there and they answer only on PLATFORM_HOST
# (404 on every company address). Their own sweep, the allowed fields of every response and the
# every-company mode staying off, are in test_platform_signin.py.
PLATFORM_ROUTES = {
    ("POST", "/api/platform/sign-in"), ("POST", "/api/platform/sign-out"), ("GET", "/api/platform/me"),
    ("GET", "/api/platform/companies"), ("POST", "/api/platform/companies"),
    ("PUT", "/api/platform/companies/{company_id}/ai-limit"), ("GET", "/api/platform/health"),
}


def _routes() -> list[tuple[str, str, dict]]:
    from app.main import app
    return [(method.upper(), path, op) for path, ops in app.openapi()["paths"].items() for method, op in ops.items()]


def test_every_route_is_classified(client: TestClient) -> None:
    routes = {(m, p) for m, p, _ in _routes()}
    classified = {(m, p) for m, p in routes if ID_PARAM.search(p)} | BODY_OR_QUERY_ID | OWN_DATA \
        | {("GET", p) for p in LIST_ROUTES} | PLATFORM_ROUTES
    assert routes - classified == set(), "classify these routes in test_isolation_sweep.py"
    assert classified - routes == set(), "these classified routes no longer exist"


# ---------------------------------------------------------------- the two seeded companies
@dataclass
class World:
    nw: int
    bp: int
    actors: dict[str, dict]       # "owner" | "admin" | "user" -> Northwind auth headers
    bp_owner: dict
    ids: dict[str, object]        # Bluepeak's records (and Kalven's inquiry), by path parameter
    advance_ids: dict[str, int]   # Bluepeak's advances by status
    markers: list[str]            # text that must never appear in Northwind's responses
    today: date


@pytest.fixture()
def world(client: TestClient, admin_headers: dict, monkeypatch: pytest.MonkeyPatch) -> World:
    from app import config
    from app.db import session_factory
    from app.models import (AgentProposal, WaitingMessage, Advance, Assignment, ClientApproval, ClientApprovalEvidence, ClientEmail, Company, Inquiry,
                            Invoice, InvoiceLine, Party, PartyContact, Payment, PaymentAllocation, PurchaseOrder,
                            Receipt, TimeEntry, TimesheetSubmission, User)
    from scripts import seed
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    assert seed.main([]) == 0
    assert client.post("/api/inquiries", json={"kind": "contact", "topic": "Sales", "name": "Ada Kalven-Lead",
                                               "email": "ada@example.com", "subject": "Hi", "message": "Hi"}).status_code == 201
    with session_factory()() as db:
        companies = {c.slug: c.id for c in db.scalars(select(Company))}
        bp = companies["bluepeak"]
        bp_users = list(db.scalars(select(User).where(User.company_id == bp)))
        jose = next(u for u in bp_users if u.email == "jose.nunez@bluepeak.example")
        sofia = next(u for u in bp_users if u.role == "admin")
        pending = db.scalar(select(TimesheetSubmission).where(TimesheetSubmission.company_id == bp,
                                                              TimesheetSubmission.status == "submitted"))
        receipt = db.scalar(select(Receipt).where(Receipt.user_id == jose.id, Receipt.submitted_at.is_not(None)))
        advances = {a.status: a.id for a in db.scalars(select(Advance).where(Advance.company_id == bp))}
        ids = {"user_id": jose.id, "admin_id": sofia.id, "receipt_id": receipt.id, "submission_id": pending.id,
               "attachment_id": pending.attachments[0].id, "week_start": pending.week_start.isoformat(),
               "inquiry_id": db.scalar(select(Inquiry.id)),
               "party_id": db.scalar(select(Party.id).where(Party.company_id == bp, Party.parent_party_id.is_not(None))),
               "assignment_id": db.scalar(select(Assignment.id).where(Assignment.user_id == jose.id)),
               "entry_id": db.scalar(select(TimeEntry.id).where(TimeEntry.user_id == jose.id).limit(1)),
               "contact_id": db.scalar(select(PartyContact.id).where(PartyContact.company_id == bp).limit(1)),
               "email_id": db.scalar(select(ClientEmail.id).where(ClientEmail.company_id == bp).limit(1)),
               "po_id": db.scalar(select(PurchaseOrder.id).where(PurchaseOrder.company_id == bp).limit(1)),
               "approval_id": db.scalar(select(ClientApprovalEvidence.client_approval_id)
                                        .where(ClientApprovalEvidence.company_id == bp).limit(1)),
               "evidence_id": db.scalar(select(ClientApprovalEvidence.id)
                                        .where(ClientApprovalEvidence.company_id == bp).limit(1))}
        assert db.scalar(select(ClientApproval.id).where(ClientApproval.company_id == bp)) is not None
        # A Bluepeak invoice with an expense line (the seed has no invoices yet).
        invoice = Invoice(company_id=bp, party_id=ids["party_id"], period_start=date(2026, 9, 1),
                          period_end=date(2026, 9, 30), status="draft", currency="USD", total_cents=100)
        invoice.lines = [InvoiceLine(company_id=bp, kind="expense", assignment_id=ids["assignment_id"],
                                     description="Bluepeak expense", amount_cents=100, receipt_id=receipt.id)]
        db.add(invoice)
        db.commit()
        ids |= {"invoice_id": invoice.id, "line_id": invoice.lines[0].id}
        # A Bluepeak payment with one allocation (the seed has none yet).
        payment = Payment(company_id=bp, party_id=ids["party_id"], received_on=date(2026, 10, 15), amount_cents=100,
                          currency="USD", method="ach", reference="Bluepeak ACH", status="confirmed")
        payment.allocations = [PaymentAllocation(company_id=bp, invoice_id=invoice.id, amount_cents=100, status="active")]
        db.add(payment)
        db.commit()
        ids |= {"payment_id": payment.id, "allocation_id": payment.allocations[0].id}
        # A Bluepeak agent proposal, waiting for a person (the seed has none).
        proposal = AgentProposal(
            company_id=bp, run_id=f"c{bp}-po-watcher-000000000000", agent="po-watcher", action="internal_flag",
            target_kind="party", target_id=ids["party_id"], recipient_contact_ids=[], body="Bluepeak PO nearly used",
            facts={}, evidence=[], dedupe_key="po-watcher|internal_flag|bluepeak", status="proposed",
            expires_at=datetime.now(timezone.utc) + timedelta(days=7))
        db.add(proposal)
        db.commit()
        ids |= {"proposal_id": proposal.id}
        # A Bluepeak waiting client email (the daily send, P6-18), for the waiting-emails routes.
        waiting = WaitingMessage(company_id=bp, party_id=ids["party_id"], source="automatic",
                                 message_type="approval_request", related_kind="client_approval",
                                 related_id=0, dedupe_key="", to_contact_ids=[], subject="Bluepeak reminder",
                                 body="Bluepeak", status="waiting")
        db.add(waiting)
        db.commit()
        ids |= {"item_id": waiting.id}
        markers = ["bluepeak", "Bluepeak", ADMIN_EMAIL, "Kalven", "ada@example.com", "Ada Kalven-Lead",
                   *(u.full_name for u in bp_users), *(u.email for u in bp_users)]
    actors = {role: login(client, email, seed.SEED_PASSWORD) for role, email in (
        ("owner", "olivia.hart@northwind.example"), ("admin", "marcus.reed@northwind.example"),
        ("user", "priya.sharma@northwind.example"))}
    yield World(nw=companies["northwind"], bp=bp, actors=actors,
                bp_owner=login(client, "ethan.cole@bluepeak.example", seed.SEED_PASSWORD),
                ids=ids, advance_ids=advances, markers=markers, today=date.today())
    config.get_settings.cache_clear()


def _leaks(body: str, markers: list[str]) -> list[str]:
    return [m for m in markers if m in body]


def _company_fingerprint(company_id: int) -> list[tuple]:
    """Everything of one company that a stray write could change."""
    from app.db import session_factory
    tables = {"users": "email, full_name, role, is_active, token_version",
              "timesheet_submissions": "id, status, admin_comment", "receipts": "id, status, total_cents, merchant",
              "advances": "id, status, amount_cents", "advance_repayments": "id, amount_cents",
              "employee_profiles": "user_id, employee_code, job_title", "timesheet_attachments": "id, image_path",
              "parties": "id, name, type, parent_party_id", "assignments": "id, user_id, party_id, start_date, end_date, engagement_type, pay_to_party_id",
              "policy_versions": "id, scope_key, version, effective_from",
              "time_entries": "id, assignment_id, billable_override, minutes",
              "assignment_bill_rates": "id, assignment_id, rate_cents, effective_from",
              "party_contacts": "id, name, email, can_approve, is_escalation, active",
              "party_recipient_defaults": "id, message_type, contact_id, slot", "company_internal_bcc": "id, user_id",
              "client_emails": "id, status, subject, to_addresses",
              "purchase_orders": "id, number, status", "purchase_order_versions": "id, version, cap_minutes, end_date",
              "purchase_order_assignments": "id, assignment_id", "purchase_order_documents": "id, version, file_key",
              "po_flag_resolutions": "id, kind, note",
              "client_approvals": "id, status, client_regular_minutes, reminders_sent",
              "client_approval_evidence": "id, file_key", "approval_links": "id, used_at, cancelled_at",
              "invoices": "id, status, number, total_cents", "invoice_lines": "id, amount_cents",
              "invoice_submissions": "id, outcome", "payments": "id, status, amount_cents, void_requested_at",
              "payment_allocations": "id, status, amount_cents, removal_requested_at",
              "agent_proposals": "id, status, decided_by_email, applied_at", "contact_messages": "id, contact_id",
              "agent_jobs": "id, status", "agent_runs": "id, status", "agent_run_steps": "id"}
    with session_factory()() as db:
        return [(t, *row) for t, cols in tables.items()
                for row in db.execute(text(f"SELECT {cols} FROM {t} WHERE company_id = :c ORDER BY 1"),
                                      {"c": company_id}).all()]


# ---------------------------------------------------------------- 4. the restricted login
def test_the_app_runs_as_the_restricted_login(client: TestClient) -> None:
    from app.config import get_settings
    from app.db import session_factory
    with session_factory()() as db:
        if db.get_bind().dialect.name != "postgresql":
            pytest.skip("SQLite has no logins or row-level security; run the suite on PostgreSQL for this check")
        user, superuser, bypass = db.execute(text(
            "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
    assert get_settings().app_db_user, "set APP_DB_USER so the tests run as the restricted login"
    assert (user, superuser, bypass) == (get_settings().app_db_user, False, False)


# ---------------------------------------------------------------- 1. ids in paths, bodies and queries
def _bodies(w: World) -> dict[str, dict]:
    today = w.today.isoformat()
    return {
        "AccountUpdate": {"full_name": "Hijacked"},
        "DeleteAccountRequest": {"confirm_email": "jose.nunez@bluepeak.example"},
        "ProfileAssignmentIn": {"employee_code": "NW-999", "job_title": "Hijacked"},
        "ActiveUpdate": {"is_active": False},
        "ReturnTimesheetRequest": {"comment": "Hijacked"},
        "RateRequestIn": {"hourly_rate_cents": 3000, "overtime_rate_cents": 4500},
        "RejectRateRequest": {"comment": "Hijacked"},
        "AdvanceRejectIn": {"comment": "Hijacked"},
        "AdvancePaidIn": {"paid_on": today, "payment_method": "Cash"},
        "RepaymentIn": {"amount_cents": 100, "repaid_on": today, "method": "Cash"},
        "NotificationUpdate": {"notify_timesheets": True, "notify_expenses": True, "notify_advances": True},
        "InquiryHandledUpdate": {"handled": True},
        "ReceiptConfirm": {"merchant": "Hijacked", "receipt_date": today, "total_cents": 100,
                           "line_items": [{"description": "x", "amount_cents": 100, "category": "Other"}]},
        "AdvanceRecordIn": {"user_id": w.ids["user_id"], "paid_on": today, "payment_method": "Cash",
                            "category": "Other", "amount_cents": 100, "reason": "Hijacked"},
        # Bluepeak's party as the parent, Bluepeak's employee and party on the assignment.
        "PartyIn": {"name": "Hijacked", "type": "client", "parent_party_id": w.ids["party_id"]},
        "AssignmentIn": {"engagement_type": "w2", "user_id": w.ids["user_id"], "party_id": w.ids["party_id"], "start_date": today},
        "PolicyVersionIn": {"effective_from": today, "reason": "Hijacked", "changes": {"payment_terms_days": 99}},
        "PolicyChangeIn": {"effective_from": today, "changes": {"payment_terms_days": 99}},
        "TimeEntryEdit": {"billable_override": False},
        "ExpenseTagIn": {"bill_assignment_id": None, "reason": "Hijacked"},
        "BillRateIn": {"rate_cents": 1, "effective_from": today, "reason": "Hijacked"},
        "ContactIn": {"name": "Hijacked", "email": "hijack@x.com"},
        "RecipientDefaultsIn": {"defaults": {}},
        "ClientEmailCreate": {"message_type": "invoice_submission", "subject": "Hijacked"},
        "ClientEmailEdit": {"to": ["hijack@x.com"], "subject": "Hijacked", "body": "Hijacked"},
        # Bluepeak's party and assignment on a new PO.
        "PoIn": {"party_id": w.ids["party_id"], "number": "HIJACK", "cap_type": "hours", "cap_minutes": 60,
                 "start_date": today, "end_date": today, "assignment_ids": [w.ids["assignment_id"]]},
        "PoAmendIn": {"cap_minutes": 1, "end_date": today, "reason": "Hijacked"},
        "PoAssignmentsIn": {"assignment_ids": [w.ids["assignment_id"]]},
        "PoStatusIn": {"status": "closed"},
        "PoFlagResolveIn": {"kind": "terms", "note": "Hijacked"},
        # Bluepeak's assignment and contact.
        "ClientApprovalRequestIn": {"assignment_id": w.ids["assignment_id"], "start_date": today, "end_date": today},
        "ClientApprovalReceivedIn": {"regular_minutes": 60, "approver_contact_id": w.ids["contact_id"]},
        "ClientApprovalNoteIn": {"note": "Hijacked"},
        # Bluepeak's party.
        "InvoiceBuildIn": {"party_id": w.ids["party_id"], "period_start": "2026-09-01"},
        "InvoiceSubmitIn": {"channel": "email"},
        "InvoiceReasonIn": {"reason": "Hijacked"},
        "ReceiptDateIn": {"received_on": today},
        "ReminderReplyIn": {"note": "Hijacked"},
        # Bluepeak's party and invoice on a new payment; Bluepeak's invoice on an allocation.
        "PaymentIn": {"party_id": w.ids["party_id"], "received_on": today, "amount_cents": 100, "method": "ach",
                      "allocations": [{"invoice_id": w.ids["invoice_id"], "amount_cents": 100}]},
        "AllocationsIn": {"allocations": [{"invoice_id": w.ids["invoice_id"], "amount_cents": 1}]},
        "PaymentReasonIn": {"reason": "Hijacked"},
        "ProposalAcceptIn": {},
        "ProposalRejectIn": {"reason": "Hijacked"},
    }


def _query(op: dict, w: World) -> dict[str, str]:
    """Valid values for the route's required query parameters (its ids are tested via the path)."""
    defaults = {"start": (w.today - timedelta(days=60)).isoformat(), "end": w.today.isoformat(),
                "week_start": w.ids["week_start"], "day": w.today.isoformat(), "receipt_date": w.today.isoformat(),
                "agent": "deadline-guard"}
    return {p["name"]: defaults[p["name"]] for p in op.get("parameters", []) if p["in"] == "query" and p.get("required")}


def _advance_for(method: str, path: str, w: World) -> int:
    if path.endswith("/paid"):
        return w.advance_ids["approved"]
    if path.endswith("/repayments"):
        return w.advance_ids["paid"]
    return w.advance_ids["requested"]  # approve, reject, and an employee cancelling a request


def _call(client: TestClient, method: str, path: str, op: dict, w: World, headers: dict):
    url = path.replace("{week_start}", str(w.ids["week_start"])).replace("{version}", "1").replace("{attempt}", "1")
    for name in ID_PARAM.findall(path):
        value = _advance_for(method, path, w) if name == "advance_id" else w.ids[name]
        url = url.replace("{" + name + "}", str(value))
    body = None
    ref = op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {}).get("$ref")
    if ref:
        body = _bodies(w)[ref.split("/")[-1]]
    files = None
    if "multipart/form-data" in op.get("requestBody", {}).get("content", {}):
        files = {"file": ("x.pdf", b"%PDF-1.4\n", "application/pdf")}  # a valid upload, aimed at another company
    params = _query(op, w)
    if (method, path) == ("GET", "/api/admin/advances"):
        params["user_id"] = str(w.ids["user_id"])  # another company's employee, in the query string
    return client.request(method, url, headers=headers, json=body, params=params, files=files)


@pytest.mark.parametrize("actor", ["owner", "admin", "user"])
def test_another_companys_ids_are_never_found(client: TestClient, world: World, actor: str) -> None:
    before = _company_fingerprint(world.bp)
    swept = [(m, p, op) for m, p, op in _routes()
             if (m, p) not in PLATFORM_ROUTES and (ID_PARAM.search(p) or (m, p) in BODY_OR_QUERY_ID)]
    problems = []
    for method, path, op in swept:
        r = _call(client, method, path, op, world, world.actors[actor])
        admin_route = path.startswith("/api/admin")
        # The route's own role check may answer first (403); when the actor's role may use the route,
        # the record must simply not exist for them (404) — never 200, never another error.
        expected = {404} if (actor == "owner" and admin_route) or (actor == "user" and not admin_route) else {403, 404}
        leaked = _leaks(r.text, world.markers)
        if r.status_code not in expected or leaked:
            problems.append(f"{method} {path}: {r.status_code} {leaked or r.text[:120]}")
    assert problems == []
    assert _company_fingerprint(world.bp) == before  # and nothing of Bluepeak's changed


# ---------------------------------------------------------------- reading every list
@pytest.mark.parametrize("actor", ["owner", "admin", "user"])
def test_lists_show_nothing_of_another_company(client: TestClient, world: World, actor: str) -> None:
    ops = {p: op for m, p, op in _routes() if m == "GET"}
    problems = []
    for path in sorted(LIST_ROUTES):
        r = client.get(path, headers=world.actors[actor], params=_query(ops[path], world))
        if r.status_code >= 500 or (leaked := _leaks(r.text, world.markers)):
            problems.append(f"GET {path}: {r.status_code} {_leaks(r.text, world.markers)}")
    assert problems == []
    assert client.get("/api/company/logo", headers=world.actors[actor]).status_code == 404  # Bluepeak has one; Northwind doesn't


# ---------------------------------------------------------------- 2. counts and totals are exactly one's own
def _expected_pending(company_id: int) -> dict[str, int]:
    from app.db import session_factory
    sql = {
        "timesheets": "SELECT count(*) FROM timesheet_submissions s JOIN users u ON u.id = s.user_id "
                      "WHERE s.company_id = :c AND s.status = 'submitted' AND u.is_active",
        "rate_requests": "SELECT count(*) FROM users WHERE company_id = :c AND role = 'user' AND is_active "
                         "AND requested_hourly_rate_cents IS NOT NULL",
        "advances_to_approve": "SELECT count(*) FROM advances a JOIN users u ON u.id = a.user_id "
                               "WHERE a.company_id = :c AND a.status = 'requested' AND u.is_active",
        "advances_to_pay": "SELECT count(*) FROM advances a JOIN users u ON u.id = a.user_id "
                           "WHERE a.company_id = :c AND a.status = 'approved' AND u.is_active",
    }
    with session_factory()() as db:
        return {k: db.execute(text(q), {"c": company_id}).scalar() for k, q in sql.items()}


def _db_rows(sql: str, **params) -> list:
    from app.db import session_factory
    with session_factory()() as db:
        return db.execute(text(sql), params).all()


def test_counts_and_totals_are_exactly_the_companys_own(client: TestClient, world: World) -> None:
    for company_id, headers in ((world.nw, world.actors["owner"]), (world.nw, world.actors["admin"]),
                                (world.bp, world.bp_owner)):
        assert client.get("/api/admin/pending", headers=headers).json() == _expected_pending(company_id)
        employees = {r[0] for r in _db_rows("SELECT email FROM users WHERE company_id = :c AND role = 'user'", c=company_id)}
        assert {u["email"] for u in client.get("/api/admin/users", headers=headers).json()} == employees
        waiting = _db_rows("SELECT id FROM timesheet_submissions WHERE company_id = :c AND status = 'submitted'", c=company_id)
        assert len(client.get("/api/admin/timesheets", headers=headers,
                              params={"status_filter": "submitted"}).json()) == len(waiting)
        db_advances = _db_rows("SELECT amount_cents FROM advances WHERE company_id = :c", c=company_id)
        api_advances = client.get("/api/admin/advances", headers=headers).json()
        assert (len(api_advances), sum(a["amount_cents"] for a in api_advances)) == \
            (len(db_advances), sum(r[0] for r in db_advances))
        requests = _db_rows("SELECT id FROM users WHERE company_id = :c AND role = 'user' "
                            "AND requested_hourly_rate_cents IS NOT NULL", c=company_id)
        assert len(client.get("/api/admin/rate-requests", headers=headers).json()) == len(requests)

    # an employee sees exactly their own receipts and advances
    priya = _db_rows("SELECT id FROM users WHERE email = 'priya.sharma@northwind.example'")[0][0]
    receipts = _db_rows("SELECT total_cents FROM receipts WHERE user_id = :u", u=priya)
    mine = client.get("/api/receipts", headers=world.actors["user"]).json()
    assert (len(mine), sum(r["total_cents"] for r in mine)) == (len(receipts), sum(r[0] for r in receipts))
    advances = _db_rows("SELECT amount_cents FROM advances WHERE user_id = :u", u=priya)
    summary = client.get("/api/advances", headers=world.actors["user"]).json()
    assert sorted(a["amount_cents"] for a in summary["advances"]) == sorted(r[0] for r in advances)
