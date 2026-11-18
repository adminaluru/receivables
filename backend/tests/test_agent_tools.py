"""Agent tools and their two identities (Phase 6 Step 3: P6-01a, and the isolation half of P6-13).

* Every tool is well-formed: a valid name, kind and audience, a description, and JSON schemas for its
  input and output (what the Ask bar and a future MCP server read).
* A system run for one company sees only that company, for EVERY tool (the tool list comes from the
  registry, so a new tool is swept automatically, and a tool with an id in its input fails
  test_every_tool_with_an_id_is_swept until it is added to ID_ARGS).
* A delegated run sees only what its person may see: the same data as that person's own screens,
  never another person's records, never an admin tool for an employee.
* Every run is scoped to one company before its first query, never in the "every company" mode,
  and read-only; audit entries staged in a run carry its run id and the person it acted for.
"""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select, text

from tests.conftest import ADMIN_EMAIL, ADMIN_PASSWORD, login

NAME = re.compile(r"^[a-z][a-z0-9_]{2,63}$")  # also valid as an MCP / Anthropic / OpenAI tool name
# Tools that take a record's id: the input field to aim at another company's record.
ID_ARGS = {"get_invoice": ("invoice_id", "invoice"), "list_client_contacts": ("party_id", "party"),
           "deadline_facts": ("po_id", "po")}
NW_OWNER, NW_EMPLOYEE, NW_OTHER_EMPLOYEE = ("olivia.hart@northwind.example", "priya.sharma@northwind.example",
                                            "daniel.kim@northwind.example")
# Text of Bluepeak's that must never appear in anything a Northwind run returns.
BLUEPEAK_MARKERS = ("bluepeak", "Bluepeak", "BP-", "José", "Hannah Wright", "Ravi Patel", "Sofia Marin", "Ethan Cole")


def _dump(result: object) -> str:
    items = result if isinstance(result, list) else [result]
    return json.dumps([r.model_dump(mode="json") if isinstance(r, BaseModel) else r for r in items], default=str)


# ------------------------------------------------------------------ the registry (no database)
def test_every_tool_is_well_formed() -> None:
    from app.tools import REGISTRY
    from app.tools.registry import AUDIENCES, KINDS
    assert len(REGISTRY) >= 12
    for t in REGISTRY.values():
        assert NAME.match(t.name), t.name
        assert t.kind in KINDS and t.audience in AUDIENCES, t.name
        assert len(t.description) >= 40, f"{t.name}: describe it for a model that has never seen the app"
        schema = t.schema()
        json.dumps(schema)  # serialisable as it is
        assert schema["input_schema"].get("type") == "object", t.name
        assert set(schema["input_schema"].get("properties", {})) == set(t.args_model.model_fields), t.name
        out = schema["output_schema"]
        assert out.get("type") in ("object", "array") or "$ref" in out, t.name


def test_the_registry_refuses_badly_made_tools() -> None:
    from app.tools import REGISTRY
    from app.tools.registry import NoArgs, tool
    with pytest.raises(ValueError, match="kind"):
        tool("x_write", kind="write", audience="admin")  # type: ignore[arg-type]  (there is no write kind)
    with pytest.raises(ValueError, match="description"):
        @tool("x_undocumented", kind="read", audience="admin")
        def undocumented(ctx, args: NoArgs) -> list[int]:
            return []
    with pytest.raises(TypeError, match="annotate"):
        @tool("x_untyped", kind="read", audience="admin")
        def untyped(ctx, args):
            """Looks things up without saying what it takes or returns."""
    with pytest.raises(ValueError, match="twice"):
        tool("list_invoices", kind="read", audience="admin")(REGISTRY["list_invoices"].fn)
    assert not any(name.startswith("x_") for name in REGISTRY)


def test_tools_import_no_ai_library() -> None:
    """Tools stay framework-free, so the AI framework can change later (architecture L3)."""
    banned = re.compile(r"^\s*(from|import)\s+(langchain|langgraph|anthropic|openai|google\.genai|ollama)\b", re.M)
    folder = Path(__file__).resolve().parents[1] / "app" / "tools"
    for path in folder.glob("*.py"):
        assert not banned.search(path.read_text(encoding="utf-8")), path.name


def test_every_tool_with_an_id_is_swept() -> None:
    from app.tools import REGISTRY
    for t in REGISTRY.values():
        if t.kind != "read":
            continue  # propose tools: their isolation is tested in test_agent_proposals.py
        required = [n for n, f in t.args_model.model_fields.items() if f.is_required()]
        if required:
            assert t.name in ID_ARGS and ID_ARGS[t.name][0] in required, (
                f"{t.name} takes {required}: add it to ID_ARGS so its isolation is tested")


# ------------------------------------------------------------------ runs, without the seed (Kalven only)
def test_a_run_is_scoped_read_only_and_audited_with_its_run(client: TestClient) -> None:
    from app.db import session_factory
    from app.models import AuditEntry, User
    from app.services import audit
    from app.tools import REGISTRY, RunClosed, RunNotAllowed, call, delegated_run, system_run
    with session_factory()() as db:
        owner = db.scalar(select(User).where(User.email == ADMIN_EMAIL))
        db.expunge(owner)
    company_id = owner.company_id

    with system_run(company_id, "deadline-guard", REGISTRY) as ctx:
        assert ctx.run_id.startswith(f"c{company_id}-deadline-guard-")
        if ctx.db.get_bind().dialect.name == "postgresql":  # row-level security sees one company, never all
            system, scoped = ctx.db.execute(text("SELECT current_setting('app.system', true), "
                                                 "current_setting('app.company_id', true)")).one()
            assert (system, scoped) == ("off", str(company_id))
        assert ctx.actor.email == "agent:deadline-guard" and ctx.actor.id is None
        assert call(ctx, "list_invoices") == []
    with pytest.raises(RunClosed):
        call(ctx, "list_invoices")

    # a delegated run: the audit entry names the agent as actor, the person as on_behalf_of, and the run
    with delegated_run(owner, "ask-bar", REGISTRY) as ctx:
        audit.record(ctx.db, ctx.label, "agent_test", ctx.person, {"note": "made inside a run"})
        ctx.db.flush()
        entry = ctx.db.scalar(select(AuditEntry).where(AuditEntry.action == "agent_test"))
        assert (entry.actor_email, entry.on_behalf_of_id, entry.on_behalf_of_email, entry.run_id) == (
            "agent:ask-bar", owner.id, ADMIN_EMAIL, ctx.run_id)
    with session_factory()() as db:  # read-only: nothing a run did is kept
        assert db.scalar(select(AuditEntry).where(AuditEntry.action == "agent_test")) is None
        audit.record(db, "seed script", "outside_a_run", db.get(User, owner.id))
        db.commit()
        entry = db.scalar(select(AuditEntry).where(AuditEntry.action == "outside_a_run"))
        assert (entry.run_id, entry.on_behalf_of_id, entry.on_behalf_of_email) == ("", None, "")

    # the new fields reach the audit screen's API
    headers = login(client, ADMIN_EMAIL, ADMIN_PASSWORD)
    shown = client.get("/api/admin/audit", headers=headers).json()
    assert all("run_id" in e and "on_behalf_of_email" in e for e in shown)

    for bad in ("Deadline Guard", "x", "agent;drop", ""):
        with pytest.raises(RunNotAllowed):
            with system_run(company_id, bad, REGISTRY):
                pass
    with pytest.raises(RunNotAllowed):
        with system_run(999_999, "deadline-guard", REGISTRY):
            pass


# ------------------------------------------------------------------ runs on the two seeded companies
@pytest.fixture()
def seeded(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> dict:
    from app import config
    from app.db import session_factory
    from app.models import Company, Invoice, Party, PurchaseOrder, User
    from scripts import seed
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    assert seed.main([]) == 0
    with session_factory()() as db:
        companies = {c.slug: c.id for c in db.scalars(select(Company))}
        people = {u.email: u for u in db.scalars(select(User).where(User.email.like("%.example")))}
        for u in people.values():
            db.expunge(u)
        bluepeak = {"invoice": db.scalar(select(Invoice.id).where(Invoice.company_id == companies["bluepeak"])),
                    "party": db.scalar(select(Party.id).where(Party.company_id == companies["bluepeak"])),
                    "po": db.scalar(select(PurchaseOrder.id).where(PurchaseOrder.company_id == companies["bluepeak"]))}
    return {"companies": companies, "people": people, "bluepeak": bluepeak}


def test_a_system_run_sees_only_its_own_company_with_every_tool(client: TestClient, seeded: dict) -> None:
    from app.db import session_factory
    from app.errors import NotFound
    from app.models import Invoice, PurchaseOrder
    from app.tools import REGISTRY, ToolRefused, available, call, system_run
    nw = seeded["companies"]["northwind"]
    with system_run(nw, "deadline-guard", REGISTRY) as ctx:
        assert {t.name for t in available(ctx)} == {n for n, t in REGISTRY.items() if t.audience == "admin"}
        own_ids = {"invoice": ctx.db.scalar(select(Invoice.id)), "party": call(ctx, "list_clients")[0].id,
                   "po": ctx.db.scalar(select(PurchaseOrder.id))}
        for t in (t for t in available(ctx) if t.kind == "read"):  # propose tools: test_agent_proposals.py
            if t.name in ID_ARGS:
                field, kind = ID_ARGS[t.name]
                found = call(ctx, t.name, {field: own_ids[kind]})  # its own record: found
                assert found, t.name
                try:  # another company's record: not found, or nothing
                    leaked = call(ctx, t.name, {field: seeded["bluepeak"][kind]})
                except NotFound:
                    leaked = []
                assert not leaked, t.name
            else:
                found = call(ctx, t.name)
            assert not any(m in _dump(found) for m in BLUEPEAK_MARKERS), t.name
        for name in (n for n, t in REGISTRY.items() if t.audience == "self"):
            with pytest.raises(ToolRefused):  # a system run acts for nobody: no "my" records
                call(ctx, name)
        # exactly the company's own numbers, the same as counting its rows
        listed = call(ctx, "list_invoices")
        pos = call(ctx, "list_purchase_orders")
    with session_factory()() as db:
        assert len(listed) == len(db.scalars(select(Invoice).where(Invoice.company_id == nw)).all()) > 0
        assert len(pos) == len(db.scalars(select(PurchaseOrder).where(PurchaseOrder.company_id == nw)).all()) == 5

    # an agent gets only the tools on its own list
    with system_run(nw, "po-watcher", ["list_purchase_orders"]) as ctx:
        assert [t.name for t in available(ctx)] == ["list_purchase_orders"]
        with pytest.raises(ToolRefused):
            call(ctx, "list_invoices")
        with pytest.raises(ToolRefused):
            call(ctx, "no_such_tool")


def test_a_delegated_run_sees_only_what_its_person_may_see(client: TestClient, seeded: dict) -> None:
    from app.models import User
    from app.tools import REGISTRY, RunNotAllowed, ToolRefused, available, call, delegated_run
    from scripts import seed
    people = seeded["people"]

    # an employee: only their own records, exactly as on their own screen; no admin tool at all
    priya = people[NW_EMPLOYEE]
    with delegated_run(priya, "ask-bar", REGISTRY) as ctx:
        assert {t.name for t in available(ctx)} == {n for n, t in REGISTRY.items() if t.audience == "self"}
        for name in (n for n, t in REGISTRY.items() if t.audience == "admin"):
            with pytest.raises(ToolRefused):
                call(ctx, name, {ID_ARGS[name][0]: 1} if name in ID_ARGS else None)
        weeks = [w.model_dump(mode="json") for w in call(ctx, "my_timesheets")]
        assignments = [a.model_dump(mode="json") for a in call(ctx, "my_assignments")]
    headers = login(client, NW_EMPLOYEE, seed.SEED_PASSWORD)
    assert weeks == client.get("/api/timesheets/history", headers=headers).json() and weeks
    assert assignments == client.get("/api/me/assignments", headers=headers).json() and assignments
    daniel = login(client, NW_OTHER_EMPLOYEE, seed.SEED_PASSWORD)
    assert weeks != client.get("/api/timesheets/history", headers=daniel).json()

    # an owner: the admin tools, with exactly what the owner's screens show
    olivia = people[NW_OWNER]
    owner = login(client, NW_OWNER, seed.SEED_PASSWORD)
    # The first look at the invoices records the expired ones (services/invoices.record_expiry). That
    # read returns the new expired_at in UTC, later reads in the database's zone: same moment. So the
    # tool is compared with a second, ordinary read.
    client.get("/api/admin/invoices", headers=owner)
    on_screen = client.get("/api/admin/invoices", headers=owner).json()
    with delegated_run(olivia, "ask-bar", REGISTRY) as ctx:
        invoices = [i.model_dump(mode="json") for i in call(ctx, "list_invoices")]
        assert not any(m in json.dumps(invoices) for m in BLUEPEAK_MARKERS)
    assert len(invoices) == len(on_screen)
    differ = {(a["id"], k, str(a[k]), str(b.get(k))) for a, b in zip(invoices, on_screen) for k in a if a[k] != b.get(k)}
    assert not differ, sorted(differ)[:10]

    # who can't start a run: deactivated, still to choose a password, or a forged person object
    for email in ("grace.liu@northwind.example", "nora.quinn@bluepeak.example"):
        with pytest.raises(RunNotAllowed):
            with delegated_run(people[email], "ask-bar", REGISTRY):
                pass
    jose = people["jose.nunez@bluepeak.example"]
    forged = User(id=jose.id, company_id=seeded["companies"]["northwind"], email=jose.email, role="owner")
    with pytest.raises(RunNotAllowed):  # Bluepeak's person, claimed for Northwind: not found there
        with delegated_run(forged, "ask-bar", REGISTRY):
            pass
