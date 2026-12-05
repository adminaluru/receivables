"""Testing the tests (owner 2026-11-18/19): the harness runs against a Deadline guard with a planted bug,
and the cases that should notice must turn red.

    days_left_plus_one          the agent counts one day more before every deadline (a flag comes a day late)
    days_left_minus_one         ... one day less (a flag comes a day early, or overdue a day too soon)
    ageing_for_windowed_client  the ageing rule is off: windowed clients get unbilled-hours flags too

The CI test (tests/test_harness_catches_broken_agent.py) runs a small fixed set and checks the exact red
cases for each bug. The full sweep (every case, every bug) runs on demand:
    python -m scripts.eval_agents --broken-agent-sweep
"""
from collections.abc import Iterator
from contextlib import contextmanager

BUGS = ("days_left_plus_one", "days_left_minus_one", "ageing_for_windowed_client")


@contextmanager
def planted(bug: str) -> Iterator[None]:
    """The Deadline guard with `bug`, for the duration (module attributes: the runner's thread sees it)."""
    import app.agents.deadline_guard.agent  # noqa: F401  (registered first)
    from app.services import deadlines
    name, real = ("ages", deadlines.ages) if bug == "ageing_for_windowed_client" else ("days_left", deadlines.days_left)
    match bug:
        case "days_left_plus_one":
            setattr(deadlines, name, lambda deadline, today: real(deadline, today) + 1)
        case "days_left_minus_one":
            setattr(deadlines, name, lambda deadline, today: real(deadline, today) - 1)
        case "ageing_for_windowed_client":
            setattr(deadlines, name, lambda deadline: True)
        case _:
            raise ValueError(f"No planted bug {bug!r}")
    try:
        yield
    finally:
        setattr(deadlines, name, real)


def sweep(case_ids: list[str] | None = None, bugs: tuple[str, ...] = BUGS) -> dict[str, dict[str, list[str]]]:
    """{bug: {"red": [...], "green": [...], "why": {case: first reason}}} over the Deadline guard's cases
    (all, or `case_ids`), one shared set of databases (the template is built once)."""
    from evals.databases import Databases, server_url
    from evals.harness import run
    from evals.scenarios import load
    cases = [c for c in load("deadline-guard") if case_ids is None or c.id in case_ids]
    dbs = Databases(server_url())
    out = {}
    try:
        for bug in bugs:
            with planted(bug):
                results = run(cases, mock=True, databases=dbs)
            red = sorted(r.id for r in results if r.status == "fail")
            out[bug] = {"red": red, "green": sorted(r.id for r in results if r.status != "fail"),
                        "why": {r.id: (r.reasons or [""])[0] for r in results if r.status == "fail"}}
    finally:
        dbs.close()
    return out
