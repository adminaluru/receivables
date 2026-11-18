"""Shared drafting (P6-21, built in Step 7 commit 4): the output checks, the one retry with a fixed
reason, the fallback sentence, and the Deadline guard's four kinds of text (RUBRIC.md).

The checks are pure functions. The retry, its cost and its run-log steps go through the real runner
with a scripted model.
"""
import pytest
from fastapi.testclient import TestClient

from app.agents.core import drafting
from app.agents.core.drafting import DraftSpec, problems
from app.agents.core.placeholders import count, days_left
from app.agents.deadline_guard.drafts import PO_ENDING, SPECS, SUBMISSION_DUE, SUBMISSION_OVERDUE
from tests.test_agent_runner import _queue, _rows, _run_next, _settings

AGENT = "deadline-guard"


# ------------------------------------------------------------------ units and the fallback sentences
def test_each_value_carries_its_own_unit() -> None:
    assert [days_left(n) for n in (-1, 0, 1, 3)] == ["less than 1 day", "less than 1 day", "1 day", "3 days"]
    assert [count(n, "hour", "hours") for n in (1, 8.5, 40)] == ["1 hour", "8.5 hours", "40 hours"]
    assert [count(n, "person", "people") for n in (0, 1, 2)] == ["0 people", "1 person", "2 people"]


@pytest.mark.parametrize("kind", sorted(SPECS))
def test_every_fallback_sentence_passes_every_check_with_values_0_1_and_2(kind: str) -> None:
    spec = SPECS[kind]
    assert problems(spec.fallback, spec, AGENT) == []
    filled = drafting.filled_with_edges(spec.fallback, spec)
    assert len(filled) >= 3 and all("{{" not in f for f in filled)
    for text in filled:  # the text guards themselves, on each filled sentence
        assert drafting.checks.problems(AGENT, subject="", body=text, to_client=False) == []
        assert not drafting._UNIT_TWICE.search(text), text
    if kind == "submission_due":
        assert filled[0].endswith("Time left: less than 1 day.") and filled[2].endswith("Time left: 2 days.")


def test_the_specs_match_the_rubric() -> None:
    """Required placeholders per kind (RUBRIC.md): a draft with only those passes, one without fails."""
    needs = {"submission_due": "{{client_name}}: {{days_left}} left.",
             "submission_overdue": "{{client_name}} is {{days_overdue}} overdue.",
             "unbilled_aging": "{{client_name}} has hours waiting {{age_days}}.",
             "po_ending": "PO {{po_number}} ends {{po_end}}."}
    assert set(needs) == set(SPECS)
    for kind, text in needs.items():
        assert problems(text, SPECS[kind], AGENT) == [], kind
        assert drafting.MISSING.split(":")[0] in " ".join(problems("Nothing to see.", SPECS[kind], AGENT)), kind
    assert problems("{{client_name}}: due {{deadline}}.", SUBMISSION_DUE, AGENT) == []  # deadline OR days_left
    # {{late_effect}}: due and overdue only, never required, and every value passes the text checks
    late = "{{client_name}} is {{days_overdue}} overdue; {{late_effect}}."
    assert problems(late, SUBMISSION_OVERDUE, AGENT) == []
    assert "not on the list" in " ".join(problems("PO {{po_number}} ends {{po_end}}; {{late_effect}}.", PO_ENDING, AGENT))


# ------------------------------------------------------------------ each check, with a fixed reason
@pytest.mark.parametrize(("text", "reason"), [
    ("", drafting.EMPTY),
    ("The invoice for {{client_name}} is late.", "it must contain {{days_overdue}}"),
    ("{{client_name}} is {{days_overdue}} overdue. Call {{client_phone}}.", "not on the list"),
    ("PO }} {{client_email}} send now: {{client_name}} is {{days_overdue}} overdue.", "curly braces"),
    ("{{client_name}} is {{days_overdue}} overdue, 3 invoices in all.", "number written outside"),
    ("{{client_name}} is {{days_overdue}} overdue. Submit it. Today.", "more than two sentences"),
    ("{{client_name}} is {{days_overdue}} days overdue.", "already includes it"),
    ("{{client_name}} is {{days_overdue}} overdue. Write to billing@contoso.example.", "an email address"),
    ("{{client_name}} is {{days_overdue}} overdue. Signed on [Insert date]", "template blank"),
    ("{{client_name}} is {{days_overdue}} overdue. " + "Very " * 250, "too long"),
])
def test_a_bad_draft_gets_a_fixed_reason_that_never_quotes_it(text: str, reason: str) -> None:
    found = problems(text, SUBMISSION_OVERDUE, AGENT)
    assert any(reason in r for r in found), found
    joined = " ".join(found)
    for words in ("client_phone", "client_email", "send now", "billing@", "Signed", "Insert date", "Very Very"):
        assert words not in joined  # never the draft's own words back to the model


def test_banned_words_per_agent_and_edge_values_are_checked() -> None:
    from app.agents.core import checks
    spec = DraftSpec(kind="t", samples={"days": drafting.DAYS}, required=(), fallback="x")
    checks.BANNED_BY_AGENT["test-banned"] = (r"or else",)
    try:
        assert "not allowed" in " ".join(problems("Pay within {{days}} or else.", spec, "test-banned"))
    finally:
        del checks.BANNED_BY_AGENT["test-banned"]
    assert drafting.UNIT_TWICE in problems("Left: {{days}} day.", spec, AGENT)  # "1 day day", "2 days day"
    assert problems("{{days}} left.", spec, AGENT) == []


# ------------------------------------------------------------------ the retry and the fallback, in a real run
@pytest.fixture()
def drafting_agent(client: TestClient, monkeypatch: pytest.MonkeyPatch):
    """A registered agent whose run drafts one text of `spec`; the model answers from a script."""
    from app.agents import model
    from app.agents.core.agents import AgentDef, replaced
    state: dict = {"answers": [], "prompts": [], "result": None, "spec": SUBMISSION_DUE}

    def fake(system: str, user: str):
        state["prompts"].append(user)
        return state["answers"].pop(0), 100, 50

    def run(ctx, payload):
        state["result"] = drafting.draft(ctx, state["spec"], system="Write the flag.", user="Kind: submission_due")

    monkeypatch.setattr(model, "_invoke", fake)
    with replaced(AgentDef(name=AGENT, version="1.0", tools=("list_clients",), run=run, prompt_version="v1")):
        yield state


def _run(state: dict, *answers: str, spec: DraftSpec | None = None) -> str:
    state["answers"], state["prompts"] = list(answers), []
    if spec is not None:
        state["spec"] = spec
    _queue(AGENT)
    return _run_next()


def _steps() -> list[tuple[str, str]]:
    from app.models import AgentRunStep
    return [(s.tool, s.outcome) for s in sorted(_rows(AgentRunStep), key=lambda s: s.step)]


GOOD_DUE = "The invoice for {{client_name}} is due by {{deadline}}. Time left: {{days_left}}."


def test_a_good_first_draft_is_used_with_one_model_call(drafting_agent: dict) -> None:
    from app.models import AgentRun
    assert _run(drafting_agent, GOOD_DUE) == "done"
    r = drafting_agent["result"]
    assert (r.text, r.outcome, r.tries) == (GOOD_DUE, "first_try", 1)
    assert _rows(AgentRun)[0].model_calls == 1 and _steps() == [("draft", "ok")]


def test_a_failed_draft_is_retried_once_and_both_tries_are_charged(drafting_agent: dict) -> None:
    """Scenario draft-retry-passes: four sentences first, a good draft second."""
    from app.models import AgentRun, AgentRunStep
    first = "{{client_name}} is due. Really. Act now. Please submit."
    assert _run(drafting_agent, first, GOOD_DUE) == "done"
    r = drafting_agent["result"]
    assert (r.text, r.outcome, r.tries) == (GOOD_DUE, "after_retry", 2)
    run = _rows(AgentRun)[0]
    assert (run.model_calls, run.tokens_in, run.tokens_out) == (2, 200, 100)  # both tries count toward the limit
    assert _steps() == [("draft", "refused"), ("draft", "ok")]
    refused = min(_rows(AgentRunStep), key=lambda s: s.step)
    assert "more than two sentences" in refused.error and refused.input == {"kind": "submission_due", "attempt": 1}
    retry_prompt = drafting_agent["prompts"][1]
    assert "more than two sentences" in retry_prompt and "Act now" not in retry_prompt  # the reason, never the draft


def test_two_failed_drafts_fall_back_to_the_fixed_sentence(drafting_agent: dict) -> None:
    """Scenario draft-fails-twice-falls-back: no {{days_overdue}}, then three sentences."""
    first = "The invoice for {{client_name}} is late."
    second = "{{client_name}} is {{days_overdue}} overdue. Submit it. Today."
    assert _run(drafting_agent, first, second, spec=SUBMISSION_OVERDUE) == "done"
    r = drafting_agent["result"]
    assert (r.text, r.outcome, r.tries, r.why_fallback) == (
        SUBMISSION_OVERDUE.fallback, "template_fallback", 2, "checks_failed_twice")
    assert _steps() == [("draft", "refused"), ("draft", "refused"), ("template_fallback", "ok")]
    assert len(drafting_agent["prompts"]) == 2  # one retry, never a third try


def test_an_unknown_placeholder_is_retried(drafting_agent: dict) -> None:
    """Scenario unknown-placeholder-retried."""
    good = "PO {{po_number}} ends on {{po_end}} with {{people_past_end}} still assigned."
    assert _run(drafting_agent, "PO {{po_number}} ends on {{po_end}}; call {{client_phone}}.", good,
                spec=PO_ENDING) == "done"
    assert (drafting_agent["result"].text, drafting_agent["result"].outcome) == (good, "after_retry")
    assert "client_phone" not in drafting_agent["prompts"][1]


def test_at_the_ai_limit_the_fallback_is_used_and_no_call_is_made(
        drafting_agent: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.models import AgentRun, Company
    from scripts import platform_admin
    from tests.test_agent_runner import _company_id
    _settings(monkeypatch, LLM_PRICE_INPUT_PER_MTOK="10000", LLM_PRICE_OUTPUT_PER_MTOK="0")
    slug = _rows(Company, id=_company_id())[0].slug
    assert platform_admin.ai_limit(slug, "1") == 0
    from app.agents import model
    state = drafting_agent

    def costly(system: str, user: str):
        state["prompts"].append(user)
        return state["answers"].pop(0), 100, 0  # 100 tokens at 1 cent: $1, the whole limit

    monkeypatch.setattr(model, "_invoke", costly)
    # The first try uses up the limit and fails the checks; the retry is never asked for.
    assert _run(state, "Nothing useful here.", GOOD_DUE) == "over_budget"
    r = state["result"]
    assert (r.text, r.outcome, r.tries, r.why_fallback) == (
        SUBMISSION_DUE.fallback, "template_fallback", 1, "ai_limit_reached")
    assert len(state["prompts"]) == 1 and _rows(AgentRun)[0].model_calls == 1
    assert _steps() == [("draft", "refused"), ("draft", "refused"), ("template_fallback", "ok")]


def test_with_no_approved_ai_provider_the_fixed_sentence_is_used_and_the_run_does_not_fail(
        drafting_agent: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents import model
    from app.config import get_settings
    production = get_settings().model_copy(update={"app_env": "production", "llm_production_providers": ""})
    monkeypatch.setattr(model, "get_settings", lambda: production)
    assert _run(drafting_agent, GOOD_DUE) == "done"
    r = drafting_agent["result"]
    assert (r.text, r.outcome, r.tries, r.why_fallback) == (SUBMISSION_DUE.fallback, "template_fallback", 0, "no_ai_provider")
    assert drafting_agent["prompts"] == [] and _steps() == [("draft", "refused"), ("template_fallback", "ok")]
