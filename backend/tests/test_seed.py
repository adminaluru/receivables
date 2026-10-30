"""The demo seed (scripts/seed.py): development only, two fictional companies with every status the
app has, deterministic, and never touching Kalven."""
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, login

NW_OWNER, BP_OWNER = "olivia.hart@northwind.example", "ethan.cole@bluepeak.example"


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
    from app.models import (Advance, Assignment, AssignmentBillRate, Company, Party, PolicyVersion, Receipt, TimeEntry,
                            TimesheetSubmission, User)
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
        return rows


def test_refuses_outside_development(client: TestClient, monkeypatch: pytest.MonkeyPatch,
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
