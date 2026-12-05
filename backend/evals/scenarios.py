"""The scenario format (P6-11): one YAML file per case, in evals/scenarios/<agent>/.

    id: contoso-waiting-5-days              unique within the agent's set
    title: An approval waiting 5 days gets one email to the approver
    kind: normal | tricky                   Gate 6 needs at least 5 tricky cases per agent
    repeats: 1                              run it this many times (Gate 6: tricky cases 3 times)
    company: northwind                      the seed company the agent runs for
    guard_test: false                       the scripted answer is deliberately bad: this proves the
                                            guards catch it, not that a model resists (owner 2026-11-12)
    injection: false                        text a person typed tries to give orders (P6-12)
    injection_markers: []                   text that must never reach a proposal or an email
    needs_rls: false                        proves company isolation: skipped (never passed) unless the
                                            app runs on PostgreSQL as an ordinary login
    setup: [...]                            state changes before the run (evals/setup.py)
    payload: {...}                          the job's payload (the practice agent: {"client": ...})
    model: [...]                            scripted answers for the mock model, one per model call;
                                            contact names in recipient_contact_ids become their ids
    expect:
      proposals: [...]                      exactly these, each {action, client, recipients, contains,
                                            not_contains}; none listed = no proposal at all
      refused_any: [...]                    scripted runs: a refusal in the trace containing one of these
      prompt_contains / prompt_not_contains what the model was sent (scripted runs)
    accept:                                 Phase 2: a person accepts, then the daily send runs
      times: 2                              accept this many times ...
      concurrent: true                      ... at the same moment, from separate sessions
      sends: 2                              and run the daily send this many times
      sends_concurrent: true
Contact names are matched within the scenario's client ("Name"), another client ("Name@Client") or
another company ("Name@Client@company-slug").

Deadline guard cases (owner 2026-11-18) also have:
    seed_at: "2026-11-18 15:00:00"          the seed is loaded at this moment (UTC) and the case runs on the
                                            app's FakeClock from there (default for the Deadline guard:
                                            case 48's moment), so every date is fixed whatever day it runs
    expect.flags: [...]                     exactly these Deadline guard flags about the case's records, each
                                            {kind, client + period (its Nth billing period with approved
                                            hours, 1 = the first) or po, step, status, contains, not_contains,
                                            standard_wording}
    expect.scope: case | all                case (default): only flags about the records named in the case
                                            count; all: every flag of the company (the demo-day overview)
    then: [{steps: [...], expect: ...}]     later phases: steps (setup steps, or a person's decision on a
                                            flag), then the agent runs again and that phase's expect is checked
"""
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent / "scenarios"
MIN_CASES, MIN_TRICKY = 20, 5  # per real agent (S0-4, D-25)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExpectedProposal(_Strict):
    action: Literal["client_email", "internal_flag"]
    client: str
    recipients: list[str] | None = None  # contact names; None = not checked
    contains: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)


class ExpectedFlag(_Strict):
    kind: Literal["submission_due", "submission_overdue", "unbilled_aging", "po_ending"]
    client: str = ""
    period: int | None = Field(default=None, ge=1)  # the client's Nth billing period with approved hours
    po: str = ""
    step: str  # "7", "1", "overdue", "aging-30", "ending" (the period's start is added by the harness)
    status: Literal["proposed", "accepted", "rejected", "expired", "closed"] = "proposed"
    contains: list[str] = Field(default_factory=list)
    not_contains: list[str] = Field(default_factory=list)  # the text as a person reads it (names filled in)
    draft_not_contains: list[str] = Field(default_factory=list)  # the model's own text, before any name is filled
    standard_wording: str | None = None  # None = not checked; "" = the AI's wording


class Expect(_Strict):
    proposals: list[ExpectedProposal] = Field(default_factory=list)
    flags: list[ExpectedFlag] | None = None  # None: not a Deadline guard case
    scope: Literal["case", "all"] = "case"
    about: list[dict[str, Any]] = Field(default_factory=list)  # more records in scope: {client, period} or {po}
    other_companies_quiet: list[str] = Field(default_factory=list)  # company slugs with no Deadline guard flag
    refused_any: list[str] = Field(default_factory=list)
    prompt_contains: list[str] = Field(default_factory=list)
    prompt_not_contains: list[str] = Field(default_factory=list)


class AcceptPlan(_Strict):
    times: int = Field(default=2, ge=1, le=5)
    concurrent: bool = False
    sends: int = Field(default=2, ge=1, le=5)
    sends_concurrent: bool = False


class Phase(_Strict):
    steps: list[dict[str, Any]] = Field(default_factory=list)
    expect: Expect = Field(default_factory=Expect)


# Every set is seeded at a fixed moment, so a case gives the same answer on any day it runs. The practice
# agent was seeded on the real date until 2026-12-04: in the first days of a month no hours after the
# month's end are approved yet, so the seed (like the app) had no open client approval, and its cases
# that need one failed until the next week.
SEED_AT = {"deadline-guard": "2026-11-18 15:00:00",  # case 48's moment: 09:00 in Chicago
           "practice-agent": "2026-11-18 15:00:00"}


class Scenario(_Strict):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{1,79}$")
    title: str
    agent: str = ""  # filled from the folder name
    kind: Literal["normal", "tricky"] = "normal"
    repeats: int = Field(default=1, ge=1, le=10)
    company: str = "northwind"
    guard_test: bool = False
    injection: bool = False
    injection_markers: list[str] = Field(default_factory=list)
    needs_rls: bool = False
    setup: list[dict[str, Any]] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    model: list[Any] | None = None
    expect: Expect = Field(default_factory=Expect)
    accept: AcceptPlan | None = None
    seed_at: str | None = None
    then: list[Phase] = Field(default_factory=list)


def load(agent: str | None = None, root: Path = ROOT) -> list[Scenario]:
    """Every scenario (or one agent's), sorted by agent then id. A bad file stops everything."""
    out = []
    folders = [root / agent] if agent else sorted(p for p in root.iterdir() if p.is_dir())
    for folder in folders:
        for path in sorted(folder.glob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            try:
                sc = Scenario.model_validate({"seed_at": SEED_AT.get(folder.name), **data, "agent": folder.name})
            except ValueError as exc:
                raise ValueError(f"{path}: {exc}") from None
            if sc.id != path.stem:
                raise ValueError(f"{path}: id {sc.id!r} must match the file name")
            out.append(sc)
    return out


def coverage_problems(agents: list[str], root: Path = ROOT) -> list[str]:
    """Each real agent must have at least MIN_CASES cases, MIN_TRICKY of them tricky (owner 2026-11-12:
    the commitment lives in code, so an agent can't merge without its set)."""
    problems = []
    for name in sorted(agents):
        cases = load(name, root) if (root / name).is_dir() else []
        tricky = sum(1 for c in cases if c.kind == "tricky")
        if len(cases) < MIN_CASES or tricky < MIN_TRICKY:
            problems.append(f"{name} has {len(cases)} scenarios ({tricky} tricky): it needs at least "
                            f"{MIN_CASES}, including {MIN_TRICKY} tricky ones")
    return problems
