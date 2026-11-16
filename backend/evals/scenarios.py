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


class Expect(_Strict):
    proposals: list[ExpectedProposal] = Field(default_factory=list)
    refused_any: list[str] = Field(default_factory=list)
    prompt_contains: list[str] = Field(default_factory=list)
    prompt_not_contains: list[str] = Field(default_factory=list)


class AcceptPlan(_Strict):
    times: int = Field(default=2, ge=1, le=5)
    concurrent: bool = False
    sends: int = Field(default=2, ge=1, le=5)
    sends_concurrent: bool = False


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


def load(agent: str | None = None, root: Path = ROOT) -> list[Scenario]:
    """Every scenario (or one agent's), sorted by agent then id. A bad file stops everything."""
    out = []
    folders = [root / agent] if agent else sorted(p for p in root.iterdir() if p.is_dir())
    for folder in folders:
        for path in sorted(folder.glob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            try:
                sc = Scenario.model_validate({**data, "agent": folder.name})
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
