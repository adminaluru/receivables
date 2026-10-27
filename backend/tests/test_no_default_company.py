"""No fallback to the default company (Kalven) at runtime (P1-10). The default company exists for the
migration backfill and, in development only, the ADMIN_EMAIL owner bootstrap. A row without a company,
or a website form with no receiving company, is an error — never quietly Kalven's."""
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import DatabaseError

CONTACT = {"kind": "contact", "topic": "Sales", "name": "Ada", "email": "ada@example.com",
           "subject": "Hello", "message": "Hi"}


@pytest.mark.parametrize("env, runs", [("development", True), ("production", False)])
def test_admin_email_owner_bootstrap_runs_only_in_development(client: TestClient, monkeypatch: pytest.MonkeyPatch,
                                                              env: str, runs: bool) -> None:
    from app import config, main
    from app.services import users
    calls: list[str] = []
    monkeypatch.setattr(users, "ensure_default_owner", lambda db, email, password: calls.append(email))
    monkeypatch.setenv("APP_ENV", env)
    config.get_settings.cache_clear()
    try:
        main.bootstrap_default_owner()
    finally:
        config.get_settings.cache_clear()
    assert bool(calls) is runs


def test_a_row_without_a_company_is_refused_not_given_to_kalven(client: TestClient, admin_headers: dict) -> None:
    from app.db import session_factory
    from app.models import TimeEntry
    with session_factory()() as db:  # a background (system) session: no company scope at all
        db.add(TimeEntry(user_id=1, work_date=date(2026, 10, 5), week_start=date(2026, 10, 4), minutes=60))
        with pytest.raises(DatabaseError, match="company_id"):  # NOT NULL: refused by the database itself
            db.flush()


def test_website_form_with_no_receiving_company_saves_nothing(client: TestClient) -> None:
    from app.db import session_factory
    from app.models import Company, Inquiry
    with session_factory()() as db:
        for company in db.scalars(select(Company)):
            company.website_inquiries_enabled = False
        db.commit()
    r = client.post("/api/inquiries", json=CONTACT)
    assert r.status_code == 400 and "isn't available" in r.json()["detail"]
    with session_factory()() as db:
        assert db.scalar(select(func.count(Inquiry.id))) == 0
