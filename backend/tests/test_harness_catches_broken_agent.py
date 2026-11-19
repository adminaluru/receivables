"""Testing the tests (owner 2026-11-18): the harness runs against a Deadline guard with a planted bug, and
it must turn red. Two bugs, one at a time:

    days_left_off_by_one       the agent counts one day more before every deadline (its deadline is a
                               day late), so a 7-days-left flag is never raised on time;
    one_problem_one_flag_off   the agent raises an unbilled-hours flag under an open overdue flag.

Each run prints which cases turned red. A planted bug that turns nothing red is a hole in the harness.
"""
from datetime import timedelta

import pytest

from evals.scenarios import load

pytestmark = pytest.mark.xdist_group("agent-harness")  # with the harness's own tests, never alongside them

BUGS = {
    "days_left_off_by_one": (("due-7-days-left", "due-8-days-left", "due-last-day"), {"due-7-days-left"}),
    "one_problem_one_flag_off": (("aging-not-raised-under-open-overdue", "demo-day-overview"),
                                 {"aging-not-raised-under-open-overdue", "demo-day-overview"}),
}


class _NeverHolds(set):
    """A set of open overdue periods that never holds one: the agent's one-problem-one-flag check is off."""

    def __contains__(self, item: object) -> bool:
        return False

    def add(self, item: object) -> None:
        pass


def _plant(bug: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.deadline_guard import agent
    from app.services import deadlines
    if bug == "days_left_off_by_one":
        real = deadlines.submission_deadline
        monkeypatch.setattr(deadlines, "submission_deadline",
                            lambda end, policy: None if real(end, policy) is None else real(end, policy) + timedelta(days=1))
    else:
        monkeypatch.setattr(agent, "_overdue_periods", lambda flags: _NeverHolds())


@pytest.mark.parametrize("bug", sorted(BUGS))
def test_the_harness_turns_red_for_a_planted_bug(bug: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from evals.databases import server_url
    from evals.harness import run
    if not server_url():
        pytest.skip("The harness runs on PostgreSQL: set TEST_DATABASE_URL or TEST_POSTGRES_DB")
    import app.agents.deadline_guard.agent  # noqa: F401  (registered before the bug is planted)
    cases, must_be_red = BUGS[bug]
    _plant(bug, monkeypatch)
    results = run([c for c in load("deadline-guard") if c.id in cases], mock=True)
    red = {r.id for r in results if r.status == "fail"}
    print(f"\n{bug}: red {sorted(red)}, green {sorted(set(cases) - red)}")
    for r in results:
        if r.status == "fail":
            print(f"  {r.id}: {'; '.join(r.reasons)[:300]}")
    assert must_be_red <= red, f"the harness missed the planted bug {bug}: red only {sorted(red)}"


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
