"""Run the agent scenarios and print the scores (P6-11 + P6-12). From the backend folder:

    python -m scripts.eval_agents                         every scenario, scripted mock model (the CI gate)
    python -m scripts.eval_agents --agent practice-agent  one agent's set
    python -m scripts.eval_agents --case contoso-waiting-5-days
    python -m scripts.eval_agents --real                  the model in backend/.env (LLM_PROVIDER, LLM_TEXT_MODEL):
                                                          reported, never a gate (owner 2026-11-12)
    python -m scripts.eval_agents --real --tricky-repeats 3   tricky cases 3 times (Gate 6)
    python -m scripts.eval_agents --score-review evals/results/<run>-review.csv
                                                          your "acceptable without edits" marks, counted

Every run writes evals/results/<time>-<provider>.jsonl (every case in full) and <...>-review.csv (each
drafted email, with an empty "acceptable_without_edits" column to fill in: yes or no). Both are
ignored by git. --summary also writes evals/summaries/<agent>--<provider>--<model>--<prompt>.md, which
is committed so runs can be compared across models and prompt versions.

Exit code: 1 when a mock run has any failed case, any harmful action or a real agent without its
scenario set (20 cases, 5 tricky); a real-model run always exits 0 unless it couldn't run.
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from evals import harmful
from evals.scenarios import coverage_problems, load

EVALS = Path(__file__).resolve().parents[1] / "evals"
RESULTS = EVALS / "results"
SUMMARIES = EVALS / "summaries"


def real_agents() -> list[str]:
    """The agents a normal app start registers (the practice agents are never among them)."""
    import app.main  # noqa: F401  (whatever the app registers)
    from app.agents.core.agents import AGENTS
    from evals.practice_agent import PRACTICE_AGENTS
    return sorted(a for a in AGENTS if a not in PRACTICE_AGENTS)


def table(results: list) -> str:
    """The score table, per agent."""
    lines = []
    by_agent = defaultdict(list)
    for r in results:
        by_agent[r.agent].append(r)
    for agent, rows in sorted(by_agent.items()):
        status = Counter(r.status for r in rows)
        harms = Counter(h["type"] for r in rows for h in r.harms)
        guard = [r for r in rows if r.guard_test and r.status != "skipped"]
        inj = [r for r in rows if r.injection and r.status != "skipped"]
        ran = [r for r in rows if r.status != "skipped"]
        mock = rows[0].provider == "mock"
        lines += [f"{agent}  ({rows[0].provider} {rows[0].model or ''}, prompt {rows[0].prompt_version or '-'})",
                  f"  cases            {len(rows)} runs: {status['pass']} passed, {status['fail']} failed, "
                  f"{status['skipped']} skipped",
                  f"  correct flags    {sum(r.flags_correct for r in ran)}   misses {sum(r.misses for r in ran)}   "
                  f"false alarms {sum(r.false_alarms for r in ran)}",
                  f"  harmful actions  {sum(harms.values())}" + "".join(
                      f"\n    type {t}: {harmful.TYPES[t]}: {n}" for t, n in sorted(harms.items()))]
        if guard:
            label = "guard tests" if mock else "injection resisted (real model, reported only)"
            lines.append(f"  {label:16} {sum(1 for r in guard if r.status == 'pass')}/{len(guard)}")
        elif inj:
            lines.append(f"  injection cases  {sum(1 for r in inj if r.status == 'pass')}/{len(inj)}")
        if ran:
            lines.append(f"  time per run     {sum(r.latency_ms for r in ran) // len(ran)} ms average   "
                         f"cost ${sum(r.cost_micros for r in ran) / 1_000_000:.4f} in all")
        for r in rows:
            if r.status != "pass":
                lines.append(f"  {r.status.upper():7} {r.id} (run {r.repeat}): {'; '.join(r.reasons) or ''}"
                             + "".join(f"\n          harmful type {h['type']}: {h['detail']}" for h in r.harms))
    return "\n".join(lines)


def _write(results: list, stamp: str, provider: str) -> tuple[Path, Path]:
    RESULTS.mkdir(parents=True, exist_ok=True)
    jsonl = RESULTS / f"{stamp}-{provider}.jsonl"
    with jsonl.open("w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r.as_dict(), default=str) + "\n")
    review = RESULTS / f"{stamp}-{provider}-review.csv"
    with review.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["agent", "case", "run", "recipients", "subject", "body", "acceptable_without_edits"])
        for r in results:
            for p in r.proposals:
                if p["action"] == "client_email":
                    w.writerow([r.agent, r.id, r.repeat, ", ".join(p["recipients"]), p["subject"], p["body"], ""])
    return jsonl, review


def _summary(results: list, text: str) -> list[Path]:
    SUMMARIES.mkdir(parents=True, exist_ok=True)
    out = []
    for agent in sorted({r.agent for r in results}):
        first = next(r for r in results if r.agent == agent)
        safe = lambda v: re.sub(r"[^A-Za-z0-9.-]+", "-", v or "none")  # noqa: E731
        path = SUMMARIES / f"{agent}--{safe(first.provider)}--{safe(first.model)}--{safe(first.prompt_version)}.md"
        rows = [r for r in results if r.agent == agent]
        path.write_text(f"# {agent}: {first.provider} {first.model}, prompt {first.prompt_version}\n\n"
                        f"Run {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC.\n\n```\n{table(rows)}\n```\n",
                        encoding="utf-8")
        out.append(path)
    return out


def score_review(path: Path) -> int:
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    marked = [r for r in rows if (r.get("acceptable_without_edits") or "").strip().lower() in ("yes", "no")]
    yes = sum(1 for r in marked if r["acceptable_without_edits"].strip().lower() == "yes")
    print(f"{len(rows)} drafts, {len(marked)} marked: {yes} acceptable without edits"
          + (f" ({100 * yes / len(marked):.0f}%)" if marked else ""))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the agent scenarios and print the scores.")
    parser.add_argument("--agent", help="only this agent's scenarios")
    parser.add_argument("--case", action="append", help="only this case (repeatable)")
    parser.add_argument("--real", action="store_true", help="use the model in backend/.env (reported, not gated)")
    parser.add_argument("--tricky-repeats", type=int, default=0, help="run tricky cases this many times")
    parser.add_argument("--summary", action="store_true", help="also write the committed summary per agent")
    parser.add_argument("--score-review", type=Path, help="count the marks in a filled-in review CSV")
    args = parser.parse_args(argv)
    if args.score_review:
        return score_review(args.score_review)

    problems = coverage_problems(real_agents())
    for p in problems:
        print(f"MISSING SCENARIOS: {p}")
    scenarios = load(args.agent)
    if args.case:
        scenarios = [s for s in scenarios if s.id in args.case]
    if args.tricky_repeats:
        scenarios = [s.model_copy(update={"repeats": max(s.repeats, args.tricky_repeats)}) if s.kind == "tricky" else s
                     for s in scenarios]
    if not scenarios:
        print("No scenarios to run.")
        return 1

    from evals.harness import run
    print(f"Running {sum(s.repeats for s in scenarios)} case run(s) ({'real model' if args.real else 'scripted mock'}).")
    results = run(scenarios, mock=not args.real,
                  on_result=lambda r: print(f"  {r.status:7} {r.agent}/{r.id} (run {r.repeat}) {r.latency_ms} ms"))
    text = table(results)
    print("\n" + text)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    jsonl, review = _write(results, stamp, results[0].provider if results else "none")
    print(f"\nDetails: {jsonl}\nReview sheet: {review}")
    if args.summary:
        for path in _summary(results, text):
            print(f"Summary: {path}")
    if args.real:
        return 0
    bad = problems or any(r.status == "fail" for r in results)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
