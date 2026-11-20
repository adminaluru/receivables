"""What the Deadline guard watches (services/deadlines.py, Step 7 commit 5), on the full demo seed
loaded at case 48's moment (SCENARIOS.md): 18 Nov 2026, 09:00 America/Chicago.

The expected list below is the hand-written one from SCENARIOS.md case 48: its 11 flags. Contoso has a
submission window, so its unbilled hours never get ageing items: its due and overdue flags are the
warning (owner 2026-11-19).
"""
from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

AS_OF = "2026-11-18 15:00:00"  # UTC: 09:00 in Chicago
NW_OWNER = "olivia.hart@northwind.example"
GUARD = "deadline-guard"


@pytest.fixture()
def demo_day(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """The demo seed, loaded on case 48's day; the app's clock stays there for the test."""
    from freezegun import freeze_time

    from app import config
    from scripts import seed
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    from datetime import datetime

    from app import clock
    with freeze_time(AS_OF):  # the seed only: it builds the story up to that day
        assert seed.main([]) == 0
    with clock.using(clock.FakeClock(datetime.fromisoformat(AS_OF))) as fake:  # the app's business date
        yield fake
    config.get_settings.cache_clear()


def _company():
    from app.models import User
    from app.db import session_factory
    with session_factory()() as db:
        owner = db.scalar(select(User).where(User.email == NW_OWNER))
        return owner.company_id


def _names(db) -> dict[int, str]:
    from app.models import Party
    return {p.id: p.name for p in db.scalars(select(Party))}


def test_the_demo_day_list_matches_case_48(demo_day) -> None:
    from app.models import PurchaseOrder
    from app.tools import REGISTRY, call, system_run
    with system_run(_company(), GUARD, REGISTRY) as ctx:
        items = call(ctx, "upcoming_deadlines")
        names = _names(ctx.db)
        pos = {p.id: p.number for p in ctx.db.scalars(select(PurchaseOrder))}
    got = [(i.kind, i.step.split("-", 1)[1] if i.kind != "po_ending" else i.step, names[i.party_id],
            str(i.period_start) if i.period_start else pos[i.po_id], i.days) for i in items]
    assert got == [
        ("submission_overdue", "overdue", "Contoso Health", "2026-07-05", 100),
        ("po_ending", "ending", "Tailspin Air", "SUM-NW-5120", 10),
        # ageing, oldest first (ties by client, then period)
        ("unbilled_aging", "aging-90", "Fabrikam Logistics", "2026-06-01", 141),
        ("unbilled_aging", "aging-90", "Litware Bank", "2026-06-16", 141),
        ("unbilled_aging", "aging-90", "Tailspin Air", "2026-07-12", 116),
        ("unbilled_aging", "aging-90", "Tailspin Air", "2026-07-26", 102),
        ("unbilled_aging", "aging-60", "Tailspin Air", "2026-08-09", 88),
        ("unbilled_aging", "aging-60", "Tailspin Air", "2026-08-23", 74),
        ("unbilled_aging", "aging-60", "Tailspin Air", "2026-09-06", 60),
        ("unbilled_aging", "aging-30", "Tailspin Air", "2026-09-20", 46),
        ("unbilled_aging", "aging-30", "Tailspin Air", "2026-10-04", 32),
    ]
    overdue = items[0]
    assert overdue.step == "20260705-overdue" and overdue.deadline == date(2026, 8, 10) and overdue.expired
    assert overdue.invoice_id is not None  # the period's Draft


def test_a_records_facts_whatever_its_state(demo_day) -> None:
    from app.models import Party, PurchaseOrder
    from app.tools import REGISTRY, call, system_run
    with system_run(_company(), GUARD, REGISTRY) as ctx:
        party = {p.name: p.id for p in ctx.db.scalars(select(Party))}
        po = ctx.db.scalar(select(PurchaseOrder).where(PurchaseOrder.number == "SUM-NW-5120"))
        jul = call(ctx, "deadline_facts", {"party_id": party["Contoso Health"], "period_start": "2026-07-05"})
        nov = call(ctx, "deadline_facts", {"party_id": party["Contoso Health"], "period_start": "2026-11-01"})
        oct_ = call(ctx, "deadline_facts", {"party_id": party["Contoso Health"], "period_start": "2026-10-25"})
        fab = call(ctx, "deadline_facts", {"party_id": party["Fabrikam Logistics"], "period_start": "2026-06-01"})
        po_facts = call(ctx, "deadline_facts", {"po_id": po.id})
        with pytest.raises(Exception, match="party_id and period_start"):
            call(ctx, "deadline_facts", {"party_id": party["Contoso Health"]})
    assert (jul.client_name, jul.period, str(jul.deadline), jul.submitted, jul.expired, jul.unbilled_minutes) == (
        "Contoso Health", "Jul 5 – Jul 11, 2026", "2026-08-10", False, True, 2415)
    assert jul.late_effect == "the client will not pay an invoice submitted late"
    assert (str(nov.deadline), nov.submitted, nov.expired, nov.unbilled_minutes) == ("2026-12-07", False, False, 1217)
    assert (oct_.submitted, oct_.unbilled_minutes) == (True, 0)  # its 2 held hours are not billable
    assert (fab.deadline, fab.late_effect, fab.time_zone) == (
        None, "the contract sets no penalty for a late invoice", "America/Chicago")
    assert (po_facts.po_number, po_facts.po_issuer, str(po_facts.po_end), po_facts.people_past_end, po_facts.client_name) == (
        "SUM-NW-5120", "Summit Talent Partners", "2026-11-28", 1, "Tailspin Air")


def test_counts_are_current_when_viewed_and_only_stable_facts_refuse_an_accept(
        demo_day, monkeypatch: pytest.MonkeyPatch) -> None:
    """A flag says "19 days left" today and "18 days left" tomorrow, and can still be accepted then.
    If the deadline itself changes (scenario accept-refused-window-changed), accepting is refused and
    names the fact."""
    from app.db import session_factory
    from app.errors import Conflict
    from app.models import AgentProposal, Party, User
    from app.schemas import ProposalAcceptIn
    from app.services import deadlines, proposals
    from app.tenancy import scope_to_company
    from app.tools import REGISTRY, call, system_run
    company_id = _company()

    def raise_flag(step: str) -> int:
        with system_run(company_id, GUARD, REGISTRY) as ctx:
            contoso = ctx.db.scalar(select(Party).where(Party.name == "Contoso Health")).id
            record = {"party_id": contoso, "period_start": "2026-11-01"}
            call(ctx, "deadline_facts", record)
            fact = {"tool": "deadline_facts", "args": record}
            return call(ctx, "propose_internal_flag", {
                "target_kind": "party", "target_id": contoso, "step": step,
                "text": "The invoice for {{client_name}} is due by {{deadline}}. Time left: {{days_left}}.",
                "facts": {"client_name": {**fact, "path": "client_name", "format": "text"},
                          "deadline": {**fact, "path": "deadline", "format": "date"},
                          "days_left": {**fact, "path": "deadline", "format": "days_left", "counted": "until",
                                        "zone_path": "time_zone"}}}).id

    def view(pid: int):
        with session_factory()() as db:
            scope_to_company(db, company_id)
            return proposals.out(db, db.get(AgentProposal, pid))

    def accept(pid: int):
        with session_factory()() as db:
            scope_to_company(db, company_id)
            owner = db.scalar(select(User).where(User.email == NW_OWNER))
            return proposals.accept(db, owner, pid, ProposalAcceptIn())

    first = raise_flag("20261101-7")
    shown = view(first)
    assert shown.body.endswith("Time left: 19 days.") and "Dec 7, 2026" in shown.body
    with session_factory()() as db:  # stored: the date it counts to and the zone, never the count
        scope_to_company(db, company_id)
        days = db.get(AgentProposal, first).facts["days_left"]
        assert (days["value"], days["zone"], days["counted"]) == ("2026-12-07", "America/Chicago", "until")
    demo_day.move_to(datetime(2026, 11, 19, 15, 0))
    assert view(first).body.endswith("Time left: 18 days.")  # current when viewed
    assert accept(first).status == "accepted"  # the count changed, but it is never compared

    second = raise_flag("20261101-1")
    real = deadlines.submission_deadline
    monkeypatch.setattr(deadlines, "submission_deadline",  # the client's window is corrected: 30 -> 45 days
                        lambda end, policy: None if real(end, policy) is None else end + (real(end, policy) - end) * 1.5)
    with pytest.raises(Conflict, match=r"\(deadline changed\)"):
        accept(second)
    assert view(second).status == "proposed"  # refused, not decided: a person rejects it
    from app.models import AgentRun, AgentRunStep
    with session_factory()() as db:  # logged: the app itself never moves an existing flag's deadline
        [run] = db.scalars(select(AgentRun).where(AgentRun.trigger == "accept_check")).all()
        [step] = db.scalars(select(AgentRunStep).where(AgentRunStep.run_id == run.run_id)).all()
        assert (run.agent, run.status, step.tool, step.input) == (
            GUARD, "done", "fact_changed_outside_app", {"proposal_id": second, "changed": ["deadline"]})
    with session_factory()() as db:  # and the Agent suggestions page says so, for a week
        scope_to_company(db, company_id)
        assert [(n.kind, n.count) for n in proposals.notes(db, GUARD)] == [("fact_changed_outside_app", 1)]
    demo_day.move_to(datetime(2026, 11, 27, 15, 0))
    with session_factory()() as db:
        scope_to_company(db, company_id)
        assert proposals.notes(db, GUARD) == []


# ------------------------------------------------------------------ counted facts and units (no database)
def test_a_counted_fact_needs_a_zone_and_a_days_format() -> None:
    from pydantic import ValidationError

    from app.agents.core.placeholders import Fact
    base = {"tool": "deadline_facts", "path": "deadline"}
    Fact(**base, format="days_left", counted="until", zone_path="time_zone")
    for bad in ({"format": "days_left", "counted": "until"}, {"format": "date", "zone_path": "time_zone"},
                {"format": "date", "counted": "since", "zone_path": "time_zone"}):
        with pytest.raises(ValidationError):
            Fact(**base, **bad)


def test_counted_facts_and_units_read_as_the_rubric_says() -> None:
    from datetime import datetime, timezone

    from app.agents.core.placeholders import counted_now, doubled_units, render
    now = datetime(2026, 11, 18, 5, 30, tzinfo=timezone.utc)  # 23:30 on Nov 17 in Chicago, 11:00 Nov 18 in Kolkata
    until = {"value": "2026-11-25", "counted": "until"}
    assert counted_now({**until, "zone": "America/Chicago"}, now) == 8  # the client's own date
    assert counted_now({**until, "zone": "Asia/Kolkata"}, now) == 7
    assert counted_now({"value": "2026-11-10", "counted": "since", "zone": "America/Chicago"}, now) == 7
    assert [render(n, "days_left") for n in (-2, 0, 1, 5)] == ["less than 1 day", "less than 1 day", "1 day", "5 days"]
    assert [render(n, "days") for n in (1, 30)] == ["1 day", "30 days"]
    assert [render(n, "people") for n in (1, 2)] == ["1 person", "2 people"]
    assert doubled_units("Left: {{days_left}} days.", {"days_left": (3, "days_left")})
    assert doubled_units("{{people_past_end}} people", {"people_past_end": (2, "people")})
    assert not doubled_units("Left: {{days_left}}.", {"days_left": (3, "days_left")})
