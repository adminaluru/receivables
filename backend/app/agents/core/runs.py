"""The run log (P6-14, P6-13): one agent_runs row per run, its tool calls in agent_run_steps.

Written in the runner's own system sessions with the company set on every row, so a run that fails or
is rolled back is still logged. Usage is saved after every model call, so the monthly AI limit sees
a running job's cost at once (agents/core/budget.py).
"""
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update

from app.db import session_factory
from app.models import AgentProposal, AgentRun, AgentRunStep, RunStatus


def start(company_id: int, run_id: str, agent: str, *, version: str = "", trigger: str = "", job_id: int | None = None,
          on_behalf_of_id: int | None = None, provider: str = "", model: str = "", prompt_version: str = "",
          status: str = RunStatus.RUNNING, error: str = "") -> None:
    now = datetime.now(timezone.utc)
    with session_factory()() as db:
        db.add(AgentRun(company_id=company_id, run_id=run_id, job_id=job_id, agent=agent, agent_version=version,
                        trigger=trigger, on_behalf_of_id=on_behalf_of_id, provider=provider, model=model,
                        prompt_version=prompt_version, status=status, error=error, started_at=now,
                        finished_at=None if status == RunStatus.RUNNING else now, proposal_ids=[]))
        db.commit()


def add_usage(run_id: str, tokens_in: int, tokens_out: int, cost_micros: int) -> None:
    """One model call's usage, added to the run's row at once (no row = a run the runner didn't start)."""
    with session_factory()() as db:
        db.execute(update(AgentRun).where(AgentRun.run_id == run_id).values(
            model_calls=AgentRun.model_calls + 1, tokens_in=AgentRun.tokens_in + tokens_in,
            tokens_out=AgentRun.tokens_out + tokens_out, cost_micros=AgentRun.cost_micros + cost_micros))
        db.commit()


def proposals_of(run_id: str) -> list[int]:
    with session_factory()() as db:
        return list(db.scalars(select(AgentProposal.id).where(AgentProposal.run_id == run_id)
                               .order_by(AgentProposal.id)).all())


def finish(company_id: int, run_id: str, status: str, error: str = "", *, steps: list[dict] | None = None,
           read_untrusted: bool = False, prompt_version: str = "") -> list[int]:
    """Close the run's row with its outcome, and write its tool calls. Returns its proposal ids."""
    proposal_ids = proposals_of(run_id)
    with session_factory()() as db:
        values = {"status": status, "error": error[:2000], "finished_at": datetime.now(timezone.utc),
                  "proposal_ids": proposal_ids, "tool_calls": len(steps or []), "read_untrusted": read_untrusted}
        if prompt_version:
            values["prompt_version"] = prompt_version
        db.execute(update(AgentRun).where(AgentRun.run_id == run_id, AgentRun.status == RunStatus.RUNNING)
                   .values(**values))
        for s in steps or []:
            db.add(AgentRunStep(company_id=company_id, run_id=run_id, **s))
        db.commit()
    return proposal_ids


def purge_old_steps(days: int, now: datetime | None = None) -> int:
    """Full tool traces older than `days` are deleted; run summaries stay."""
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    with session_factory()() as db:
        n = db.execute(delete(AgentRunStep).where(AgentRunStep.created_at < cutoff)).rowcount or 0
        db.commit()
    return n
