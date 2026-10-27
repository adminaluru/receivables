"""The demo seed (scripts/seed.py): development only, two fictional companies with every status the
app has, deterministic, and never touching Kalven."""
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
    from app.models import Advance, Receipt, TimeEntry, TimesheetSubmission, User
    with session_factory()() as db:
        users = {u.id: u.email for u in db.scalars(select(User).where(User.email.like("%.example")))}
        rows = [("user", email) for email in sorted(users.values())]
        rows += sorted(("minutes", users[e.user_id], e.work_date.isoformat(), e.minutes)
                       for e in db.scalars(select(TimeEntry)) if e.user_id in users)
        rows += sorted(("submission", users[s.user_id], s.week_start.isoformat(), s.status, s.regular_pay_cents or 0)
                       for s in db.scalars(select(TimesheetSubmission)) if s.user_id in users)
        rows += sorted(("receipt", users[r.user_id], r.status, r.total_cents, r.merchant)
                       for r in db.scalars(select(Receipt)) if r.user_id in users)
        rows += sorted(("advance", users[a.user_id], a.status, a.amount_cents)
                       for a in db.scalars(select(Advance)) if a.user_id in users)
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
