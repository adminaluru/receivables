"""Testing the tests (owner 2026-11-18/19): the harness runs against a Deadline guard with a planted bug
(evals/broken_agents.py), and exactly the cases that should notice turn red.

A small fixed set covers both directions of a days-left mistake and the ageing rule. Every bug runs over
all five cases, so the test also proves each bug is caught by its own cases only. The full sweep, every
case against every bug, runs on demand: python -m scripts.eval_agents --broken-agent-sweep.
"""
import pytest

pytestmark = pytest.mark.xdist_group("agent-harness")  # with the harness's own tests, never alongside them

CASES = ["due-7-days-left", "overdue-not-submitted", "due-8-days-left", "due-last-day", "windowed-client-no-ageing"]
# Exactly these turn red, per planted bug, among CASES:
RED = {
    "days_left_plus_one": ["due-7-days-left", "overdue-not-submitted"],   # 7 seen as 8; -1 seen as 0
    "days_left_minus_one": ["due-8-days-left", "due-last-day"],           # 8 seen as 7; 0 seen as -1
    # 40 days old (overdue), 31 days (the day after the deadline) and 30 (the last day): an ageing flag
    "ageing_for_windowed_client": ["due-last-day", "overdue-not-submitted", "windowed-client-no-ageing"],
}


def test_the_harness_turns_exactly_the_right_cases_red_for_each_planted_bug() -> None:
    from evals.broken_agents import sweep
    from evals.databases import server_url
    if not server_url():
        pytest.skip("The harness runs on PostgreSQL: set TEST_DATABASE_URL or TEST_POSTGRES_DB")
    found = sweep(CASES)
    for bug, result in found.items():
        print()
        print(f"{bug}: red {result['red']}, green {result['green']}")
        for case, why in result["why"].items():
            print(f"  {case}: {why[:200]}")
    assert {bug: r["red"] for bug, r in found.items()} == RED


def test_the_summary_counts_drafts_and_fixed_sentences_by_reason() -> None:
    """The measures of RUBRIC.md "What gets counted", read from the run logs (no database)."""
    from types import SimpleNamespace

    from scripts.eval_agents import draft_measures, table

    def step(tool, outcome="ok", **inp):
        return {"tool": tool, "outcome": outcome, "input": inp}

    rows = [SimpleNamespace(
        agent="deadline-guard", id="a", repeat=1, status="pass", provider="mock", model="", prompt_version="v1",
        harms=[], reasons=[], guard_test=False, injection=False, flags_correct=3, misses=1, false_alarms=0,
        latency_ms=10, cost_micros=0, closed_correctly=1,
        run_steps=[step("draft", attempt=1), step("draft", "refused", attempt=1), step("draft", attempt=2),
                   step("draft", "refused", attempt=1), step("draft", "refused", attempt=2),
                   step("template_fallback", kind="po_ending", why="checks_failed_twice"),
                   step("template_fallback", kind="po_ending", why="no_ai_provider"),
                   step("time_limit_reached", fixed_sentences=2), step("cap_reached", "refused", not_raised=4)])]
    m = draft_measures(rows)
    assert (m["first_try"], m["after_retry"], m["checks_failed_twice"], m["no_ai_provider"], m["time_limit_reached"],
            m["cap_not_raised"], m["closed"], m["invalid_cases"]) == (1, 1, 1, 1, 2, 4, 1, 1)
    text = table(rows)
    assert "INVALID" in text and "misses 5" in text  # 1 miss + 4 not raised at the cap
    assert "model fallbacks  1 (33% of drafts)" in text and "no AI provider 1" in text
