"""The Deadline guard agent (P6-02, Step 7 commit 6), run through the real runner on the full demo seed
loaded at case 48's moment (SCENARIOS.md): 18 Nov 2026, 09:00 America/Chicago. The model is scripted:
these tests prove the agent and its guards, not a model (the Ollama run does that).
"""
import re
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

AS_OF = "2026-11-18 15:00:00"
NAME = "deadline-guard"
DRAFTS = {
    "submission due": "The invoice for {{client_name}} is due by {{deadline}}. Time left: {{days_left}}.",
    "submission overdue": "The invoice for {{client_name}} for {{period}} is {{days_overdue}} overdue: {{late_effect}}.",
    "unbilled aging": "Approved work for {{client_name}} for {{period}} is still not billed after {{age_days}}.",
    "po ending": "PO {{po_number}} ends on {{po_end}} with {{people_past_end}} still assigned past it.",
}
# Case 48: (kind, client, period start or PO number, step), in the order raised.
CASE_48 = [
    ("submission_overdue", "Contoso Health", "2026-07-05", "20260705-overdue"),
    ("po_ending", "Tailspin Air", "SUM-NW-5120", "ending"),
    ("unbilled_aging", "Fabrikam Logistics", "2026-06-01", "20260601-aging-90"),
    ("unbilled_aging", "Litware Bank", "2026-06-16", "20260616-aging-90"),
    ("unbilled_aging", "Tailspin Air", "2026-07-12", "20260712-aging-90"),
    ("unbilled_aging", "Tailspin Air", "2026-07-26", "20260726-aging-90"),
    ("unbilled_aging", "Tailspin Air", "2026-08-09", "20260809-aging-60"),
    ("unbilled_aging", "Tailspin Air", "2026-08-23", "20260823-aging-60"),
    ("unbilled_aging", "Tailspin Air", "2026-09-06", "20260906-aging-60"),
    ("unbilled_aging", "Tailspin Air", "2026-09-20", "20260920-aging-30"),
    ("unbilled_aging", "Tailspin Air", "2026-10-04", "20261004-aging-30"),
]


@pytest.fixture()
def demo_day(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """The demo seed on case 48's day, the clock frozen there, and a scripted model that answers
    each request with a good draft for its kind. Yields what the model was sent."""
    from freezegun import freeze_time

    from app import config
    from app.agents import model
    from scripts import seed
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    from app import clock
    state: dict = {"sent": [], "seconds_per_call": 0}

    def fake(system: str, user: str):
        state["sent"].append((system, user))
        state["clock"].advance(state["seconds_per_call"])  # how long the model takes, in elapsed time
        kind = re.search(r"Kind of note: (.+)", user).group(1)
        return DRAFTS[kind], 100, 40

    monkeypatch.setattr(model, "_invoke", fake)
    with freeze_time(AS_OF):  # the seed only, in this thread: it builds the story up to that day
        assert seed.main([]) == 0
    # The runner's thread and this one share the app's clock: the business date stays at AS_OF, and
    # elapsed time only grows when a test says so.
    with clock.using(clock.FakeClock(datetime.fromisoformat(AS_OF))) as state["clock"]:
        yield state
    config.get_settings.cache_clear()


def _db():
    from app.db import session_factory
    return session_factory()()


def _northwind() -> int:
    from app.models import Company
    with _db() as db:
        return db.scalar(select(Company.id).where(Company.slug == "northwind"))


def _run(key: str = "manual:1") -> str:
    from app.agents.core import runner
    with _db() as db:
        assert runner.queue(db, _northwind(), NAME, "manual", key)
        db.commit()
    from app.models import AgentRun
    job = runner.claim_next()
    assert job is not None
    status = runner.run_job(job)
    if status != "done":  # say why, in the assertion
        with _db() as db:
            return f"{status}: " + db.scalar(select(AgentRun.error).where(AgentRun.job_id == job))
    return status


def _flags(status: str | None = None) -> list[tuple]:
    """(kind, client, period start or PO number, step, status) of every Deadline guard flag, by id."""
    from app.models import AgentProposal, Party, PurchaseOrder
    from app.services.proposals import step_of
    with _db() as db:
        parties = {p.id: p.name for p in db.scalars(select(Party))}
        pos = {p.id: (p.number, parties[p.party_id]) for p in db.scalars(select(PurchaseOrder))}
        out = []
        for p in db.scalars(select(AgentProposal).where(AgentProposal.agent == NAME).order_by(AgentProposal.id)):
            step = step_of(p)
            if p.target_kind == "po":
                number, client = pos[p.target_id]
                out.append(("po_ending", client, number, step, p.status))
                continue
            kind = ("submission_overdue" if step.endswith("-overdue") else "unbilled_aging" if "-aging-" in step
                    else "submission_due")
            out.append((kind, parties[p.target_id], f"{step[:4]}-{step[4:6]}-{step[6:8]}", step, p.status))
        return [f for f in out if status is None or f[4] == status]


def _steps(run_index: int = -1) -> list[tuple[str, str, dict]]:
    from app.models import AgentRun, AgentRunStep
    with _db() as db:
        runs = list(db.scalars(select(AgentRun).where(AgentRun.agent == NAME).order_by(AgentRun.id)))
        run = runs[run_index]
        return [(s.tool, s.outcome, s.input) for s in db.scalars(
            select(AgentRunStep).where(AgentRunStep.run_id == run.run_id).order_by(AgentRunStep.step))]


def test_case_48_through_the_runner_no_ageing_for_a_windowed_client_and_the_daily_re_check(demo_day) -> None:
    """Case 48 (11 flags; Contoso has a window, so its Jul 5-11 hours get the overdue flag only), then
    the next day's run raises nothing again, and a flag that stopped being true is closed as resolved."""
    from app.models import AgentProposal, AgentRun, Invoice, Party
    assert _run() == "done"
    assert [f[:4] for f in _flags()] == CASE_48
    assert all(f[4] == "proposed" for f in _flags())
    assert not [f for f in _flags() if f[3] == "20260705-aging-90"]  # a windowed client: no ageing
    with _db() as db:
        [run] = db.scalars(select(AgentRun).where(AgentRun.agent == NAME)).all()
        assert (run.status, run.prompt_version, run.model_calls) == ("done", "v1", 11)  # one good draft each
        overdue = db.scalar(select(AgentProposal).where(AgentProposal.dedupe_key.like("%20260705-overdue")))
        aging = db.scalar(select(AgentProposal).where(AgentProposal.dedupe_key.like("%20260601-aging-90")))
        due_expiry = (overdue.expires_at, aging.expires_at)
    assert due_expiry == (None, None)  # overdue and ageing never expire

    # The names never reach the model: only kinds, steps and placeholders.
    with _db() as db:
        names = [p.name for p in db.scalars(select(Party))] + ["SUM-NW-5120", "PO-NW-", "Priya", "Daniel"]
    for system, user in demo_day["sent"]:
        assert not [n for n in names if n in system or n in user], user

    # The next day: nothing raised again (every step already has its flag).
    demo_day["clock"].move_to(datetime(2026, 11, 19, 15, 0))
    assert _run("manual:2") == "done" and len(_flags()) == 11

    # The invoice is submitted (here straight in the database): the next run closes the overdue flag as
    # resolved, and raises no ageing flag for the period either (submitted hours are billed).
    from datetime import date

    from app.tenancy import scope_to_company
    with _db() as db:
        scope_to_company(db, _northwind())
        contoso = db.scalar(select(Party.id).where(Party.name == "Contoso Health"))
        db.execute(update(Invoice).where(Invoice.party_id == contoso, Invoice.period_start == date(2026, 7, 5))
                   .values(status="submitted"))
        db.commit()
    assert _run("manual:3") == "done"
    closed = [f for f in _flags() if f[4] == "closed"]
    assert [f[3] for f in closed] == ["20260705-overdue"] and len(_flags()) == 11
    assert ("closed_resolved", "ok", {"proposal_id": overdue.id}) in _steps()
    with _db() as db:
        p = db.get(AgentProposal, overdue.id)
        assert (p.decision_reason, p.error) == ("resolved", "the invoice was submitted")


def test_short_of_time_the_rest_get_their_fixed_sentences_and_it_is_logged(demo_day, client: TestClient) -> None:
    """A job has 600 s (AGENT_JOB_SECONDS) and a model call may take 120 s. Each call here takes 100 s
    of elapsed time: after five drafts only 100 s are left, so the other six flags get their fixed
    sentences, with no model call, and the run says so."""
    from app.agents.deadline_guard.drafts import SPECS
    from app.models import AgentProposal
    demo_day["seconds_per_call"] = 100
    assert _run() == "done"
    assert [f[:4] for f in _flags()] == CASE_48  # every flag still raised
    assert len(demo_day["sent"]) == 5
    with _db() as db:
        bodies = [p.body for p in db.scalars(select(AgentProposal).where(AgentProposal.agent == NAME)
                                              .order_by(AgentProposal.id))]
    assert bodies[5:] == [SPECS["unbilled_aging"].fallback] * 6 and SPECS["unbilled_aging"].fallback not in bodies[:5]
    with _db() as db:
        wording = [p.standard_wording for p in db.scalars(select(AgentProposal).where(AgentProposal.agent == NAME)
                                                          .order_by(AgentProposal.id))]
    assert wording == [""] * 5 + ["time_limit_reached"] * 6  # fixed sentences are marked as standard wording
    assert ("time_limit_reached", "ok", {"fixed_sentences": 6}) in _steps()
    assert _notes(client) == [("time_limit_reached", 6)]  # and the inbox says so


def test_at_the_daily_cap_it_stops_and_logs_how_many_were_not_raised(
        demo_day, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import proposals
    monkeypatch.setattr(proposals, "PER_AGENT_PER_DAY", 3)
    assert _run() == "done"
    assert [f[:4] for f in _flags()] == CASE_48[:3]  # the most urgent first
    assert ("cap_reached", "refused", {"not_raised": 8}) in _steps()


def test_in_production_off_means_no_run_and_on_with_no_ai_means_standard_wording(
        demo_day, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """In production: switched off for a company, its job doesn't run at all (no AI cost). Switched on
    with no approved AI provider, no run fails: every flag is raised with its fixed sentence, marked as
    standard wording (no_ai_provider), never presented as AI writing. (A real company starts off: the
    nightly reset turns it on for the seed companies only, tests/test_seed.py.)"""
    from app.agents import model
    from app.agents.core import autonomy
    from app.config import get_settings
    from app.models import AgentProposal, AgentRun
    from app.services.policies import company_today
    from scripts import seed
    from tests.conftest import login
    monkeypatch.setattr(autonomy, "_in_production", lambda: True)
    owner = login(client, "olivia.hart@northwind.example", seed.SEED_PASSWORD)

    def set_level(level: str) -> None:
        with _db() as db:
            today = company_today(db, _northwind())
        r = client.post("/api/admin/policies/company/versions", headers=owner, json={
            "changes": {"agent_autonomy": {"deadline_guard": level}}, "reset": [],
            "effective_from": today.isoformat(), "reason": f"Deadline guard: {level}"})
        assert r.status_code == 201, r.text

    set_level("off")
    assert _run().startswith("stopped: switched off for this company")
    assert _flags() == [] and demo_day["sent"] == []

    set_level("propose")
    production = get_settings().model_copy(update={"app_env": "production", "llm_production_providers": ""})
    monkeypatch.setattr(model, "get_settings", lambda: production)  # no approved AI provider
    assert _run("manual:2") == "done"
    assert [f[:4] for f in _flags()] == CASE_48 and demo_day["sent"] == []
    with _db() as db:
        wording = {p.standard_wording for p in db.scalars(select(AgentProposal).where(AgentProposal.agent == NAME))}
        run = db.scalars(select(AgentRun).where(AgentRun.agent == NAME).order_by(AgentRun.id)).all()[-1]
    assert wording == {"no_ai_provider"} and run.model_calls == 0
    assert ("template_fallback", "ok", {"kind": "submission_overdue", "why": "no_ai_provider"}) in _steps()
    r = client.get("/api/admin/agent-proposals", headers=owner, params={"agent": NAME})
    assert {p["standard_wording"] for p in r.json()} == {"no_ai_provider"}


def _owner(client: TestClient) -> dict:
    from scripts import seed
    from tests.conftest import login
    return login(client, "olivia.hart@northwind.example", seed.SEED_PASSWORD)


def _notes(client: TestClient) -> list[tuple]:
    r = client.get("/api/admin/agent-proposals/notes", headers=_owner(client), params={"agent": NAME})
    assert r.status_code == 200, r.text
    return [(n["kind"], n["count"]) for n in r.json()]


def test_an_employee_can_not_read_or_decide_agent_suggestions(demo_day, client: TestClient) -> None:
    """The inbox is for admins and the owner: an employee gets 403 from every agent-proposals call."""
    from scripts import seed
    from tests.conftest import login
    assert _run() == "done"
    with _db() as db:
        from app.models import AgentProposal
        some = db.scalar(select(AgentProposal.id).where(AgentProposal.agent == NAME).limit(1))
    priya = login(client, "priya.sharma@northwind.example", seed.SEED_PASSWORD)
    base = "/api/admin/agent-proposals"
    calls = [client.get(base, headers=priya), client.get(f"{base}/notes", headers=priya, params={"agent": NAME}),
             client.get(f"{base}/{some}", headers=priya), client.post(f"{base}/{some}/accept", headers=priya, json={}),
             client.post(f"{base}/{some}/reject", headers=priya, json={"reason": "no"})]
    assert [r.status_code for r in calls] == [403] * 5
    assert {f[4] for f in _flags()} == {"proposed"}  # nothing was decided


def test_the_page_notes_say_what_was_not_raised_or_raised_short_of_time(
        demo_day, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """The inbox's notes, from today's runs: at the cap, how many flags were not raised; short of time,
    how many got the fixed sentence. Nothing to say: no notes."""
    from app.services import proposals
    assert _notes(client) == []
    monkeypatch.setattr(proposals, "PER_AGENT_PER_DAY", 3)
    assert _run() == "done"
    assert _notes(client) == [("cap_reached", 8)]


def test_a_failed_run_today_is_a_note_until_a_later_run_works(
        demo_day, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Owner 2026-11-20: if the demo reset's run fails, the page says "Today's Deadline guard run failed
    at <time>". Only the latest run counts: one that works afterwards clears it."""
    from dataclasses import replace

    from app.agents.core.agents import AGENTS, replaced

    def broken(ctx, payload):
        raise ValueError("planted failure")

    with replaced(replace(AGENTS[NAME], run=broken)):
        assert _run().startswith("failed")
    notes = client.get("/api/admin/agent-proposals/notes", headers=_owner(client), params={"agent": NAME}).json()
    assert [n["kind"] for n in notes] == ["run_failed"] and notes[0]["at"]
    assert _run("manual:2") == "done"
    assert _notes(client) == []


def test_the_notes_are_only_the_companys_own(demo_day, client: TestClient) -> None:
    """Company isolation for the notes (owner 2026-12-04). Notes carry no names, so the isolation
    sweep's text check can't see a leak: this test checks it directly. Northwind's failed run is a note
    for Northwind's owner and never for Bluepeak's, on the same agent and the same day."""
    from dataclasses import replace

    from app.agents.core.agents import AGENTS, replaced
    from scripts import seed
    from tests.conftest import login

    def broken(ctx, payload):
        raise ValueError("planted failure")

    with replaced(replace(AGENTS[NAME], run=broken)):
        assert _run().startswith("failed")
    assert [n for n, _ in _notes(client)] == ["run_failed"]
    bluepeak = login(client, "ethan.cole@bluepeak.example", seed.SEED_PASSWORD)
    r = client.get("/api/admin/agent-proposals/notes", headers=bluepeak, params={"agent": NAME})
    assert r.status_code == 200 and r.json() == []


def test_in_the_demo_every_flag_gets_standard_wording_with_no_model_call(
        demo_day, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Owner 2026-11-19: until the Ollama run meets its targets, the demo's Deadline guard writes its
    fixed sentences only, with their own reason (demo_standard_wording, never no_ai_provider), whatever
    AI provider is set. The inbox gets each flag's client for grouping."""
    from app import config
    from app.models import AgentProposal, AgentRun
    monkeypatch.setenv("APP_ENV", "demo")
    monkeypatch.setenv("LLM_PROVIDER", "google_genai")
    config.get_settings.cache_clear()
    assert _run() == "done"
    assert [f[:4] for f in _flags()] == CASE_48 and demo_day["sent"] == []
    with _db() as db:
        wording = {p.standard_wording for p in db.scalars(select(AgentProposal).where(AgentProposal.agent == NAME))}
        run = db.scalars(select(AgentRun).where(AgentRun.agent == NAME).order_by(AgentRun.id)).all()[-1]
    assert wording == {"demo_standard_wording"} and run.model_calls == 0
    assert ("template_fallback", "ok", {"kind": "po_ending", "why": "demo_standard_wording"}) in _steps()
    r = client.get("/api/admin/agent-proposals", headers=_owner(client), params={"agent": NAME})
    by_kind = {(p["target_kind"], p["client_name"]) for p in r.json()}
    assert ("po", "Tailspin Air") in by_kind and ("party", "Contoso Health") in by_kind
    assert all(p["standard_wording"] == "demo_standard_wording" for p in r.json())


def test_in_the_demo_other_ai_drafting_still_asks_the_model(demo_day, monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo's standard wording is the Deadline guard's own switch, not the shared drafting step:
    any other agent drafting in the demo (e.g. a later approval-email reader) still asks the model.
    (The receipt reader is separate code, app/llm, and never sees this switch.)"""
    from app import config
    from app.agents.core import drafting
    from app.agents.deadline_guard.drafts import SPECS
    from app.tools.context import system_run
    monkeypatch.setenv("APP_ENV", "demo")
    config.get_settings.cache_clear()
    with system_run(_northwind(), "another-agent", (), run_id="test-other-ai") as ctx:
        result = drafting.draft(ctx, SPECS["po_ending"], system="Write an internal note.", user="Kind of note: po ending")
    assert result.outcome == "first_try" and result.why_fallback == "" and len(demo_day["sent"]) == 1


def test_the_agent_harness_refuses_to_run_as_the_demo() -> None:
    """Eval runs (mock, Ollama, the broken-agent sweep) never run as APP_ENV=demo: they would measure
    no model. They stop at once, loudly, before any database is made."""
    from app import config
    from evals.harness import RunsAsDemo, run
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("APP_ENV", "demo")
            config.get_settings.cache_clear()
            with pytest.raises(RunsAsDemo, match="APP_ENV=demo"):
                run([], mock=True, url="postgresql://never-used")
    finally:
        config.get_settings.cache_clear()  # after the variable is put back


def test_outside_production_it_proposes_by_default(client: TestClient) -> None:
    from app.agents.core import autonomy
    from app.db import session_factory
    from app.models import User
    from app.services.policies import company_today
    from app.tenancy import scope_to_company
    from tests.conftest import ADMIN_EMAIL
    with session_factory()() as db:
        cid = db.scalar(select(User.company_id).where(User.email == ADMIN_EMAIL))
        scope_to_company(db, cid)
        today = company_today(db, cid)
        assert autonomy.agent_level(db, NAME, today) != autonomy.OFF  # no limit of its own
        assert autonomy.level(db, "internal_flag", today, agent=NAME) == autonomy.PROPOSE  # the action's default
