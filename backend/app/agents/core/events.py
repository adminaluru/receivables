"""Events (P6-01c): a service says "something happened" (an invoice was built, a PO is nearly used)
and every agent listening to it gets a job.

The job is staged in the caller's own session, so it is saved in the SAME transaction as the change
that caused it: if that change is rolled back, so is the job, and no agent ever runs about something
that didn't happen. The job key is "<event>:<ref>", so the same event never queues an agent twice.
Each agent adds the events it needs when it is built (Step 7 onwards).
"""
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.agents.core.agents import listening_to
from app.models import AgentJob, JobStatus


def record(db: Session, company_id: int, event: str, ref: str | int, payload: dict | None = None) -> int:
    """Stage a job for every agent listening to `event` (the caller commits). Returns how many."""
    queued = 0
    for agent in listening_to(event):
        try:
            with db.begin_nested():
                db.add(AgentJob(company_id=company_id, agent=agent.name, trigger="event", key=f"{event}:{ref}",
                                payload=payload or {}, status=JobStatus.QUEUED))
            queued += 1
        except IntegrityError:
            pass  # already queued for this event
    return queued
