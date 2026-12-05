"""Agent reads never write (owner, 2026-11-18; app/read_only.py).

Every read tool runs over the full demo seed, loaded at the Deadline guard's demo day (SCENARIOS.md
case 48), when a Contoso Draft invoice has expired but nobody has opened it yet. No table may change,
and the expiry stays unrecorded until a person's page (or the mail worker) records it.
"""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.conftest import login

AS_OF = "2026-11-18 15:00:00"  # 09:00 America/Chicago, as in case 48
NW_OWNER = "olivia.hart@northwind.example"


def test_a_write_inside_an_agent_read_is_refused(client: TestClient) -> None:
    from sqlalchemy import text

    from app.db import session_factory
    from app.models import Party
    from app.read_only import WriteDuringRead, agent_read, reading
    with session_factory()() as db:
        with agent_read(db):
            assert reading(db)
            db.add(Party(company_id=1, name="Not allowed", type="client"))
            with pytest.raises(WriteDuringRead, match="Party"):
                db.flush()
            db.rollback()
            with pytest.raises(WriteDuringRead, match="write statement"):
                db.execute(text("UPDATE parties SET name = name"))
            assert db.execute(text("SELECT 1")).scalar_one() == 1  # reading is fine
        assert not reading(db)


def test_every_read_tool_leaves_every_table_unchanged_and_an_expiry_unrecorded(
        client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Scenario agent-read-leaves-expiry-unrecorded."""
    from freezegun import freeze_time

    from app import config
    from app.db import session_factory
    from app.models import Invoice, Party, User
    from app.services import invoices
    from app.services.policies import company_today
    from app.tenancy import scope_to_company
    from app.tools import REGISTRY, call, delegated_run, system_run
    from evals import snapshot
    from scripts import seed
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    with freeze_time(AS_OF):
        assert seed.main([]) == 0
        with session_factory()() as db:
            owner = db.scalar(select(User).where(User.email == NW_OWNER))
            priya = db.scalar(select(User).where(User.email == "priya.sharma@northwind.example"))
            scope_to_company(db, owner.company_id)
            contoso = db.scalar(select(Party).where(Party.company_id == owner.company_id, Party.name == "Contoso Health"))
            draft = db.scalar(select(Invoice).where(Invoice.party_id == contoso.id, Invoice.status == "draft"))
            assert draft.expired_at is None and invoices.expired(db, draft, company_today(db, owner.company_id))
            draft_id, company_id, party_id = draft.id, owner.company_id, contoso.id
        reads = sorted(n for n, t in REGISTRY.items() if t.kind == "read")
        args = {"get_invoice": {"invoice_id": draft_id}, "list_client_contacts": {"party_id": party_id},
                "deadline_facts": {"party_id": party_id, "period_start": "2026-07-05"}}
        before = snapshot.take()
        seen = set()
        with system_run(company_id, "deadline-guard", REGISTRY) as ctx:
            for name in reads:
                if REGISTRY[name].audience == "admin":
                    result = call(ctx, name, args.get(name, {}))
                    seen.add(name)
                    if name == "list_invoices":
                        [row] = [i for i in result if i.id == draft_id]
                        assert row.display_status == "expired" and row.expired_at is None  # seen, not recorded
        with delegated_run(priya, "ask-bar", REGISTRY) as ctx:
            for name in reads:
                if REGISTRY[name].audience == "self":
                    call(ctx, name, {})
                    seen.add(name)
        assert seen == set(reads)
        assert snapshot.changed(before, snapshot.take()) == []  # not one row of any table changed
    # A person's page still records the expiry, as before. On the real clock (FastAPI can't build its
    # response models under freezegun's date); the window closed in August, so it is expired on any later day.
    headers = login(client, NW_OWNER, seed.seed_password())
    assert client.get("/api/admin/invoices", headers=headers).status_code == 200
    with session_factory()() as db:
        scope_to_company(db, company_id)
        assert db.get(Invoice, draft_id).expired_at is not None
    config.get_settings.cache_clear()
