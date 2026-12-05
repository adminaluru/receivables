"""The demo seed (scripts/seed.py): development or demo, never production; two fictional companies with every status the
app has, deterministic, and never touching Kalven."""
import json
from datetime import date, datetime, timedelta, timezone
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, login

NW_OWNER, BP_OWNER = "olivia.hart@northwind.example", "ethan.cole@bluepeak.example"
DEMO_PASSWORD = "Demo-Str0ng-Pass-42"


@pytest.fixture()
def development(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    from app import config
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def _fingerprint() -> list[tuple]:
    """What the seed produced, without ids or timestamps."""
    from app.db import session_factory
    from app.models import (Advance, Assignment, AssignmentBillRate, Company, Invoice, Party, Payment, PolicyVersion,
                            Receipt, TimeEntry, TimesheetSubmission, User)
    with session_factory()() as db:
        users = {u.id: u.email for u in db.scalars(select(User).where(User.email.like("%.example")))}
        parties = {p.id: p.name for p in db.scalars(select(Party))}
        clients = {a.id: parties[a.party_id] for a in db.scalars(select(Assignment))}
        rows = [("user", email) for email in sorted(users.values())]
        rows += sorted(("minutes", users[e.user_id], e.work_date.isoformat(), e.minutes, e.entry_type,
                        clients.get(e.assignment_id, "internal" if e.internal else "not assigned"))
                       for e in db.scalars(select(TimeEntry)) if e.user_id in users)
        rows += sorted(("submission", users[s.user_id], s.week_start.isoformat(), s.status, s.regular_pay_cents or 0)
                       for s in db.scalars(select(TimesheetSubmission)) if s.user_id in users)
        rows += sorted(("receipt", users[r.user_id], r.status, r.total_cents, r.merchant)
                       for r in db.scalars(select(Receipt)) if r.user_id in users)
        rows += sorted(("advance", users[a.user_id], a.status, a.amount_cents)
                       for a in db.scalars(select(Advance)) if a.user_id in users)
        # Policy versions named by what they belong to, not by ids (ids change on --reset).
        slugs = {c.id: c.slug for c in db.scalars(select(Company))}
        assignments = {a.id: (users.get(a.user_id), parties[a.party_id]) for a in db.scalars(select(Assignment))}
        rows += sorted(("assignment", str(who), client, a.engagement_type or "not set", parties.get(a.pay_to_party_id, ""))
                       for a in db.scalars(select(Assignment)) for who, client in [assignments[a.id]] if who)
        rows += sorted(("bill rate", str(assignments[r.assignment_id]), r.rate_cents, r.effective_from.isoformat(), r.reason)
                       for r in db.scalars(select(AssignmentBillRate)) if assignments[r.assignment_id][0])
        rows += sorted(("policy", slugs[v.company_id], v.scope, str(parties.get(v.party_id)),
                        str(assignments.get(v.assignment_id)), v.version, v.effective_from.isoformat(),
                        json.dumps(v.values, sort_keys=True))
                       for v in db.scalars(select(PolicyVersion)) if slugs[v.company_id] != "kalven")
        rows += sorted(("invoice", slugs[i.company_id], parties[i.party_id], i.period_start.isoformat(), i.status,
                        str(i.number), i.total_cents, str(i.invoice_date), str(i.due_date), str(i.received_on))
                       for i in db.scalars(select(Invoice)) if slugs[i.company_id] != "kalven")
        rows += sorted(("payment", slugs[p.company_id], parties[p.party_id], p.received_on.isoformat(), p.amount_cents)
                       for p in db.scalars(select(Payment)) if slugs[p.company_id] != "kalven")
        # Agent suggestions (the demo reset runs the Deadline guard): named by step and text, not ids.
        from app.models import AgentProposal
        from app.services.proposals import step_of
        rows += sorted(("proposal", slugs[p.company_id], p.agent, p.target_kind, str(step_of(p)), p.status,
                        p.standard_wording, p.body)
                       for p in db.scalars(select(AgentProposal)) if slugs[p.company_id] != "kalven")
        return rows


def _use(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    from app import config
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    config.get_settings.cache_clear()


def _seed_company_count() -> int:
    from app.db import session_factory
    from app.models import Company
    from scripts import seed
    with session_factory()() as db:
        return db.scalar(select(func.count()).select_from(Company).where(Company.slug.in_(seed.SEED_SLUGS)))


def test_refuses_in_production(client: TestClient, monkeypatch: pytest.MonkeyPatch,
                                     capsys: pytest.CaptureFixture) -> None:
    from app import config
    from scripts import seed
    monkeypatch.setenv("APP_ENV", "production")
    config.get_settings.cache_clear()
    try:
        assert seed.main([]) == 1
        assert seed.main(["--reset"]) == 1
    finally:
        config.get_settings.cache_clear()
    assert "APP_ENV=development" in capsys.readouterr().out
    assert _fingerprint() == []


def test_the_reset_never_lifts_the_append_only_guards_outside_development(
        client: TestClient, monkeypatch: pytest.MonkeyPatch, development) -> None:
    """delete_seed_companies() lifts the audit-log and policy-version guards (in its own transaction),
    so it refuses by itself outside development, even when called directly."""
    from app import config
    from app.config import NotDevelopment
    from app.db import session_factory
    from app.models import Company
    from scripts import seed
    assert seed.main([]) == 0
    monkeypatch.setenv("APP_ENV", "production")
    config.get_settings.cache_clear()
    with pytest.raises(NotDevelopment):
        seed.delete_seed_companies()
    with session_factory()() as db:
        assert db.scalar(select(func.count()).select_from(Company).where(Company.slug.in_(seed.SEED_SLUGS))) == 2


def test_seeds_two_companies_with_every_status(client: TestClient, admin_headers: dict, development) -> None:
    from app.db import session_factory
    from app.models import Advance, Company, Receipt, TimesheetSubmission, User
    from scripts import seed
    with session_factory()() as db:
        kalven_users = db.scalar(select(func.count(User.id)).where(User.company_id == 1))

    assert seed.main([]) == 0
    assert seed.main([]) == 1  # already there: refuses rather than duplicating

    with session_factory()() as db:
        companies = {c.slug: c for c in db.scalars(select(Company))}
        assert set(companies) == {"kalven", "northwind", "bluepeak"}
        nw, bp = companies["northwind"].id, companies["bluepeak"].id
        assert db.scalar(select(func.count(User.id)).where(User.company_id == nw)) == 7
        assert db.scalar(select(func.count(User.id)).where(User.company_id == bp)) == 8
        assert db.scalar(select(func.count(User.id)).where(User.company_id == 1)) == kalven_users
        for company_id in (nw, bp):
            assert {s.status for s in db.scalars(select(TimesheetSubmission).where(
                TimesheetSubmission.company_id == company_id))} == {"approved", "submitted", "returned", "draft"}
            assert {a.status for a in db.scalars(select(Advance).where(Advance.company_id == company_id))} == \
                {"requested", "approved", "rejected", "paid", "settled"}
            assert {r.status for r in db.scalars(select(Receipt).where(Receipt.company_id == company_id))} == \
                {"confirmed", "needs_review", "failed"}
        assert db.scalar(select(User).where(User.email == "jose.nunez@bluepeak.example")).full_name == "José Núñez"

    # every seeded account signs in with the shared password; the new hire must choose their own first
    nw_owner = login(client, NW_OWNER, seed.SEED_PASSWORD)
    assert client.get("/api/auth/me", headers=nw_owner).json()["must_change_password"] is False
    nora = client.post("/api/auth/login", json={"email": "nora.quinn@bluepeak.example", "password": seed.SEED_PASSWORD})
    assert nora.json()["must_change_password"] is True
    assert client.post("/api/auth/login", json={"email": "grace.liu@northwind.example",
                                                "password": seed.SEED_PASSWORD}).status_code == 401  # deactivated

    # each company sees only itself
    emails = [u["email"] for u in client.get("/api/admin/users", headers=nw_owner).json()]
    assert emails and all(e.endswith("@northwind.example") for e in emails)
    assert all(e["user_email"].endswith("@northwind.example")
               for e in client.get("/api/admin/advances", headers=nw_owner).json())
    assert not any(u["email"].endswith(".example") for u in client.get("/api/admin/users", headers=admin_headers).json())


def test_reset_recreates_identical_data_and_keeps_kalven(client: TestClient, admin_headers: dict, development) -> None:
    from scripts import seed
    assert seed.main([]) == 0
    first = _fingerprint()
    # activity in a seed company (sign-ins, an audit entry) must not block the reset
    owner = login(client, BP_OWNER, seed.SEED_PASSWORD)
    someone = client.get("/api/admin/users", headers=owner).json()[0]["id"]
    assert client.patch(f"/api/admin/users/{someone}", headers=owner, json={"full_name": "Renamed"}).status_code == 200

    assert seed.main(["--reset"]) == 0
    assert _fingerprint() == first
    assert login(client, ADMIN_EMAIL, ADMIN_PASSWORD)  # Kalven's owner untouched


def test_seeds_varied_policies_and_day_types(client: TestClient, development) -> None:
    """P2-11: the variety the dry run and the Policies screen need, in both companies."""
    from app.db import session_factory
    from app.models import Assignment, Company, Party, PolicyVersion, TimeEntry
    from app.policy.resolve import resolve_policy
    from app.tenancy import scope_to_company
    from scripts import seed
    assert seed.main([]) == 0

    with session_factory()() as db:
        assert db.scalar(select(func.count(PolicyVersion.id)).where(PolicyVersion.company_id == 1)) == 0  # Kalven
        for slug in seed.SEED_SLUGS:
            company = db.scalar(select(Company).where(Company.slug == slug))
            scope_to_company(db, company.id)
            today = date.today()
            party = {p.name: p.id for p in db.scalars(select(Party).where(Party.company_id == company.id))}

            contoso = resolve_policy(db, party["Contoso Health"], as_of=today)
            assert (contoso.values["submission_window_days"], contoso.values["missed_window_effect"]) == (30, "void")
            fabrikam = resolve_policy(db, party["Fabrikam Logistics"], as_of=today)
            assert fabrikam.values["submission_window_days"] is None
            assert (fabrikam.values["payment_terms_days"], fabrikam.values["terms_counted_from"]) == (45, "receipt_date")
            assert fabrikam.sources["payment_terms_days"] == "party"
            next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
            assert resolve_policy(db, party["Fabrikam Logistics"], as_of=next_month).values["payment_terms_days"] == 60
            assert resolve_policy(db, party["Litware Bank"], as_of=today).values["overtime_billable"] is False
            tailspin = resolve_policy(db, party["Tailspin Air"], as_of=today)
            assert (tailspin.values["approval_channel"], tailspin.values["portal_name"]) == ("portal", "Beeline")
            assert resolve_policy(db, party[seed._PRIME_VENDOR], as_of=today).sources["payment_terms_days"] == "company"

            overrides = db.scalars(select(PolicyVersion).where(PolicyVersion.company_id == company.id,
                                                               PolicyVersion.scope == "assignment")).all()
            assert len(overrides) == 1
            assignment = db.get(Assignment, overrides[0].assignment_id)
            own = resolve_policy(db, assignment_id=assignment.id, as_of=today)
            assert (own.get("overtime_multiplier"), own.sources["overtime_multiplier"]) == (2, "assignment")
            others = db.scalars(select(Assignment).where(Assignment.company_id == company.id,
                                                         Assignment.party_id == assignment.party_id,
                                                         Assignment.id != assignment.id)).all()
            assert others and all(resolve_policy(db, assignment_id=a.id, as_of=today).sources["overtime_multiplier"]
                                  != "assignment" for a in others)

            types = {e.entry_type for e in db.scalars(select(TimeEntry).where(TimeEntry.company_id == company.id))}
            assert types == {"work", "holiday", "time_off"}


# ------------------------------------------------------------------ Phase 3 Step 12: the billing month
@pytest.mark.parametrize("today", ["2026-11-04", "2026-11-01", "2026-03-04"])
def test_seeds_a_full_billing_month_whatever_day_it_runs(client: TestClient, development, today: str) -> None:
    """The last full month confirmed and invoiced in both companies. Nov 4: the brief's dates;
    Nov 1: a Sunday that starts a month (only today is after the billing month); Mar 4: a February
    of exactly four weeks, too short for 162 h without overtime (160 h, the PO 2 h short of it)."""
    from freezegun import freeze_time

    from app.db import session_factory
    from app.models import Company, TimesheetSubmission
    from scripts import seed
    with freeze_time(f"{today} 14:00:00"):  # 8:00 or 9:00 in Chicago
        assert seed.main([]) == 0
    run_day = date.fromisoformat(today)
    month_hours = 160 if today == "2026-03-04" else 162
    billing_month = (run_day.replace(day=1) - timedelta(days=1)).replace(day=1).isoformat()

    for owner, prefix in ((NW_OWNER, ""), (BP_OWNER, "BP-")):
        h = login(client, owner, seed.SEED_PASSWORD)
        listed = client.get("/api/admin/invoices", headers=h).json()
        by_client: dict[str, list[dict]] = {}
        for i in listed:
            by_client.setdefault(i["client_name"], []).append(i)
        assert all(i["number"].startswith(prefix) for i in listed if i["number"])

        # Fabrikam: the cap billed, 2 h held; +2 h amended into a supplementary invoice; Net 45 from receipt
        [main] = [i for i in by_client["Fabrikam Logistics"]
                  if i["supplements_invoice_id"] is None and i["period_start"] == billing_month]
        [extra] = [i for i in by_client["Fabrikam Logistics"] if i["supplements_invoice_id"] == main["id"]]
        assert (main["total_cents"], main["held_cents"]) == ((month_hours - 2) * 5000, 2 * 5000)
        assert (extra["total_cents"], extra["held_cents"], extra["status"]) == (10000, 0, "submitted")
        assert main["received_on"] and date.fromisoformat(main["due_date"]) == \
            date.fromisoformat(main["received_on"]) + timedelta(days=45)
        assert (extra["received_on"], extra["due_date"]) == (None, None)  # no receipt date yet: no due date
        assert main["paid_cents"] == 500_000 and main["balance_cents"] == main["total_cents"] - 500_000
        assert main["display_status"] in ("partially_paid", "overdue")
        if today == "2026-11-04":  # the brief's worked example, to the day
            assert (main["period_start"], main["invoice_date"], main["received_on"], main["due_date"]) == (
                "2026-10-01", "2026-11-01", "2026-11-03", "2026-12-18")
            assert (main["total_cents"], extra["total_cents"]) == (800_000, 10_000)

        # Contoso: an expired week, a rejected one resubmitted under its number, paid weeks, 2 h held
        contoso = by_client["Contoso Health"]
        statuses = Counter(i["display_status"] for i in contoso)
        assert statuses["expired"] == 1 and statuses["paid"] >= 2, statuses
        assert sum(i["held_cents"] for i in contoso) == 2 * 7000
        resubmitted = [d for d in (client.get(f"/api/admin/invoices/{i['id']}", headers=h).json() for i in contoso)
                       if len(d["submissions"]) == 2]
        assert len(resubmitted) == 2  # the billing month's first week, and one older week (P5-18)
        assert all(d["submissions"][0]["number"] == d["submissions"][1]["number"] for d in resubmitted)
        [month_one] = [d for d in resubmitted if d["period_start"] >= billing_month]
        assert month_one["status"] == "submitted"
        payments = client.get("/api/admin/payments", headers=h).json()
        assert any(p["client_name"] == "Contoso Health" and len(p["allocations"]) == 2 for p in payments)

        # Litware: every half month of the history and the billing month invoiced, none paid, the oldest overdue
        litware = by_client["Litware Bank"]
        assert len(litware) == 2 * (seed.HISTORY_MONTHS + 1) and all(i["paid_cents"] == 0 for i in litware)
        assert any(i["display_status"] == "overdue" for i in litware)

        # nothing dated after the day it ran; the month's invoices dated after it ended
        assert all(date.fromisoformat(i["invoice_date"]) <= run_day for i in listed if i["invoice_date"])
        assert all(date.fromisoformat(i["invoice_date"]) > date.fromisoformat(i["period_end"])
                   for i in listed if i["invoice_date"])

    with session_factory()() as db:  # the in-progress stories exist even on the 1st
        for slug in seed.SEED_SLUGS:
            company_id = db.scalar(select(Company.id).where(Company.slug == slug))
            found = {s.status for s in db.scalars(select(TimesheetSubmission).where(
                TimesheetSubmission.company_id == company_id))}
            assert {"approved", "submitted", "returned"} <= found, (slug, found)


# ------------------------------------------------------------------ P5-18: months of history
def test_seeds_months_of_history_with_stories_to_find(client: TestClient, development) -> None:
    """The history before the billing month (docs/demo-story.md): aging up to 61-90 days, a PO near its
    cap and one about to end, a PDF on every PO version, clients that pay on time, late or not at all,
    rejections, a late submitter and a slow client approver. In both companies."""
    from zoneinfo import ZoneInfo

    from freezegun import freeze_time

    from app.db import session_factory
    from app.models import (Assignment, ClientApproval, Company, Invoice, InvoiceSubmission, Party, Payment,
                            PaymentAllocation,
                            PurchaseOrder, PurchaseOrderDocument, PurchaseOrderVersion, TimesheetSubmission, User)
    from app.services import aging, purchase_orders
    from app.tenancy import scope_to_company
    from scripts import seed
    run_day = date(2026, 11, 4)
    with freeze_time("2026-11-04 14:00:00"):
        assert seed.main([]) == 0
        with session_factory()() as db:
            for slug, prefix in (("northwind", "NW"), ("bluepeak", "BP")):
                company = db.scalar(select(Company).where(Company.slug == slug))
                scope_to_company(db, company.id)
                owner = db.scalar(select(User).where(User.company_id == company.id, User.role == "owner"))
                party = {p.name: p.id for p in db.scalars(select(Party).where(Party.company_id == company.id))}

                # aging: money 1-30, 31-60 and 61-90 days late
                [total] = aging.receivables(db, owner).totals
                assert all(total.cents[k] > 0 for k in (2, 3, 4)), (slug, total.cents)

                # POs: Litware about 85% used, Tailspin's ends within 14 days, every version has its PDF
                pos = {p.number: p for p in purchase_orders.list_pos(db, owner)}
                litware = pos[f"PO-{prefix}-3300"]
                assert 80 <= (litware.used_minutes + litware.over_minutes) * 100 / litware.cap_minutes < 90
                assert pos[f"SUM-{prefix}-5120"].end_date <= run_day + timedelta(days=14)
                versions = {(v.purchase_order_id, v.version) for v in db.scalars(select(PurchaseOrderVersion).where(
                    PurchaseOrderVersion.company_id == company.id))}
                documents = {(d.purchase_order_id, d.version) for d in db.scalars(select(PurchaseOrderDocument).where(
                    PurchaseOrderDocument.company_id == company.id))}
                assert versions == documents and len(versions) == 6

                # Fabrikam pays on time, Contoso late (one only half), Litware not at all
                invoices = {i.id: i for i in db.scalars(select(Invoice).where(Invoice.company_id == company.id))}
                paid = [(invoices[a.invoice_id], p, a) for p, a in db.execute(
                    select(Payment, PaymentAllocation).join(PaymentAllocation, PaymentAllocation.payment_id == Payment.id)
                    .where(Payment.company_id == company.id)).all()]
                fabrikam = [(i, p) for i, p, _ in paid if i.party_id == party["Fabrikam Logistics"]
                            and i.period_start < date(2026, 10, 1)]
                assert len(fabrikam) >= 2 and all(p.received_on <= i.due_date for i, p in fabrikam)
                contoso = [(i, p, a) for i, p, a in paid if i.party_id == party["Contoso Health"]]
                assert any(p.received_on >= i.due_date + timedelta(days=14) for i, p, _ in contoso)
                assert any(a.amount_cents < i.total_cents and len([x for x in contoso if x[0] is i]) == 1
                           for i, _, a in contoso)
                assert not [i for i, _, _ in paid if i.party_id == party["Litware Bank"]]

                # rejected by the client: 2 at Contoso, 2 at Litware
                rejected = db.scalars(select(InvoiceSubmission).where(InvoiceSubmission.company_id == company.id,
                                                                      InvoiceSubmission.outcome == "rejected")).all()
                assert Counter(invoices[s.invoice_id].party_id for s in rejected) == {
                    party["Contoso Health"]: 2, party["Litware Bank"]: 2}

                # the Fabrikam consultant submits the older weeks late, on the Monday after
                zone = ZoneInfo("America/Chicago")
                consultant = db.scalar(select(User).where(User.company_id == company.id, User.email.like(
                    {"northwind": "daniel.kim@%", "bluepeak": "hannah.wright@%"}[slug])))
                older = [s for s in db.scalars(select(TimesheetSubmission).where(
                    TimesheetSubmission.user_id == consultant.id)) if s.week_start + timedelta(days=6) < date(2026, 10, 1)]
                assert older and all(s.submitted_at.astimezone(zone).weekday() == 0 for s in older)

                # Tailspin's approver answers 6 days after the request (or by now, if that day hasn't come);
                # the others the same day
                now = datetime.now(timezone.utc)
                client_of = {a.id: a.party_id for a in db.scalars(select(Assignment).where(
                    Assignment.company_id == company.id))}
                delays = Counter()
                for approval in db.scalars(select(ClientApproval).where(ClientApproval.company_id == company.id,
                                                                        ClientApproval.received_at.is_not(None))):
                    days = (approval.received_at - approval.requested_at).days
                    if client_of[approval.assignment_id] == party["Tailspin Air"]:
                        assert days == 6 or approval.received_at >= now - timedelta(minutes=1), days
                        delays[days] += 1
                    else:
                        assert days == 0
                assert delays[6] >= 5


def test_the_demo_seeds_and_resets_with_its_own_password(client: TestClient, monkeypatch: pytest.MonkeyPatch,
                                                         capsys: pytest.CaptureFixture, development) -> None:
    """APP_ENV=demo may seed and reset (fictional data only). Its accounts use DEMO_PASSWORD from the
    settings, never the password written in the code, and the output never shows it."""
    from scripts import seed
    _use(monkeypatch, APP_ENV="demo", DEMO_PASSWORD=DEMO_PASSWORD)
    assert seed.main([]) == 0
    first = _fingerprint()
    assert seed.main(["--reset"]) == 0
    assert _fingerprint() == first and first
    assert DEMO_PASSWORD not in capsys.readouterr().out
    assert client.post("/api/auth/login", json={"email": NW_OWNER, "password": DEMO_PASSWORD}).status_code == 200
    assert client.post("/api/auth/login", json={"email": NW_OWNER, "password": seed.SEED_PASSWORD}).status_code == 401


def test_the_demo_reset_runs_the_deadline_guard_with_standard_wording_and_repeats_exactly(
        client: TestClient, monkeypatch: pytest.MonkeyPatch, development) -> None:
    """Owner 2026-11-19: after loading the seed, the demo reset runs the real Deadline guard for the two
    fictional companies, with standard wording only (demo_standard_wording, no model call), and still
    counts today's daily job as done. A second reset recreates exactly the same data, suggestions
    included. Kalven (a real company) gets no run."""
    from app.db import session_factory
    from app.models import AgentJob, AgentProposal, AgentRun, Company, JobStatus
    from scripts import demo_reset
    _use(monkeypatch, APP_ENV="demo", DEMO_PASSWORD=DEMO_PASSWORD, LLM_PROVIDER="google_genai")
    monkeypatch.setattr(demo_reset, "write_last_reset", lambda when: None)
    assert demo_reset.reset_once() is True
    first = _fingerprint()
    assert demo_reset.reset_once() is True
    assert _fingerprint() == first

    with session_factory()() as db:
        slugs = {c.id: c.slug for c in db.scalars(select(Company))}
        flags = list(db.scalars(select(AgentProposal)))
        runs = list(db.scalars(select(AgentRun)))
        jobs = list(db.scalars(select(AgentJob)))
    assert flags and {slugs[p.company_id] for p in flags} <= set(seed_slugs())
    assert {p.agent for p in flags} == {"deadline-guard"}
    assert {p.standard_wording for p in flags} == {"demo_standard_wording"}
    assert any(p.target_kind == "po" for p in flags)  # Tailspin's PO, which the e2e test refuses
    assert runs and {r.trigger for r in runs} == {"demo_reset"} and {r.status for r in runs} == {"done"}
    assert sum(r.model_calls for r in runs) == 0  # no model call at all, whatever provider is set
    assert {slugs[r.company_id] for r in runs} == set(seed_slugs())
    daily = [j for j in jobs if j.trigger == "daily"]
    assert {slugs[j.company_id] for j in daily} == set(seed_slugs()) and {j.status for j in daily} == {JobStatus.DONE}


def seed_slugs() -> tuple[str, ...]:
    from scripts import seed
    return tuple(seed.SEED_SLUGS)


@pytest.mark.parametrize("password", ["", "too-short-1", "Hourwisely-demo-2026"])
def test_the_demo_refuses_a_missing_short_or_published_password(
        client: TestClient, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, development,
        password: str) -> None:
    """Checked before anything is deleted: a bad DEMO_PASSWORD leaves the existing demo data as it was."""
    from scripts import seed
    assert password != "Hourwisely-demo-2026" or password == seed.SEED_PASSWORD
    assert seed.main([]) == 0
    _use(monkeypatch, APP_ENV="demo", DEMO_PASSWORD=password)
    assert seed.main(["--reset"]) == 1
    assert "DEMO_PASSWORD" in capsys.readouterr().out
    assert _seed_company_count() == 2


def test_the_reset_turns_the_deadline_guard_on_for_the_seed_companies_only(
        client: TestClient, development, monkeypatch: pytest.MonkeyPatch) -> None:
    """Production default: the Deadline guard is off until a company's owner turns it on. The nightly
    reset sets it to propose for the two fictional seed companies; any other company stays off."""
    from app.agents.core import autonomy
    from app.db import session_factory
    from app.models import Company
    from app.services.policies import company_today
    from app.tenancy import scope_to_company
    from scripts import seed
    monkeypatch.setattr(autonomy, "_in_production", lambda: True)
    assert seed.main([]) == 0 and seed.main(["--reset"]) == 0
    with session_factory()() as db:
        companies = {c.slug: c.id for c in db.scalars(select(Company))}
    levels = {}
    for slug, cid in companies.items():
        with session_factory()() as db:
            scope_to_company(db, cid)
            levels[slug] = autonomy.agent_level(db, "deadline-guard", company_today(db, cid))
    assert {slug: levels[slug] for slug in seed.SEED_SLUGS} == {slug: autonomy.PROPOSE for slug in seed.SEED_SLUGS}
    others = {slug: level for slug, level in levels.items() if slug not in seed.SEED_SLUGS}
    assert others and set(others.values()) == {autonomy.OFF}  # Kalven, a real company: still off
