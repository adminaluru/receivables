"""The agent runner (P6-01c): a background thread beside the mail worker that runs agent jobs.

Each check (every AGENT_RUNNER_CHECK_SECONDS), unless the platform's off switch is on or the demo
reset has paused it:
    1. stuck jobs: a job still "running" longer than its time limit (the app stopped mid-run) is
       ended; it is queued again only if its run saved no proposal (and it has tries left);
    2. daily jobs: each company's daily agents are queued once its agents_daily_time has passed today
       (company time zone). On app start this also queues a daily job that was missed while the app
       was off; the once-a-day key ("daily:2026-11-11") makes a second one impossible;
    3. old tool traces (over AGENT_TRACE_DAYS) are deleted, once a day;
    4. due jobs are claimed one at a time with FOR UPDATE SKIP LOCKED (two app copies never claim the
       same one) and run.

Running one job: it is skipped (and logged as a run) when an emergency stop is on or the company is
over its AI limit. Otherwise the run is logged, then the agent runs inside a system run of its
company with only its own tools, in a worker thread. A job over AGENT_JOB_SECONDS ends "failed: timed
out" and the runner moves on (the thread is told to stop at its next step). Retries: only after a
temporary error (a model call timing out, a dropped connection, a database hiccup), never after the
run saved a proposal, at most MAX_TRIES tries, waiting 1, 5 then 15 minutes.
"""
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app import clock
from app.agents.core import budget, runs
from app.agents.core.agents import AGENTS, daily_agents
from app.config import get_settings
from app.db import session_factory
from app.models import AgentJob, AgentRun, Company, CompanyStatus, JobStatus, PlatformSetting, RunStatus
from app.tools.context import RunStopped, RunTimedOut, new_run_id, stop_reason, system_run

logger = logging.getLogger(__name__)

MAX_TRIES = 3
RETRY_AFTER = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
STUCK_GRACE = timedelta(seconds=60)  # on top of the job's time limit, before a "running" job counts as stuck


def _now() -> datetime:
    return clock.now()


def _temporary(exc: BaseException) -> bool:
    """Errors worth another try: the model or the network briefly failing, a database hiccup."""
    from app.agents.model import ModelTimedOut
    return isinstance(exc, (ModelTimedOut, ConnectionError, OperationalError)) or (
        isinstance(exc, TimeoutError) and not isinstance(exc, RunTimedOut))


# ------------------------------------------------------------------ switches
def switches(db: Session) -> tuple[bool, bool]:
    """(agents off for the whole platform, runner paused for the demo reset)."""
    row = db.get(PlatformSetting, 1)
    return (bool(row and row.agents_off), bool(row and row.runner_paused))


# ------------------------------------------------------------------ queueing
def queue(db: Session, company_id: int, agent: str, trigger: str, key: str, payload: dict | None = None,
          run_after: datetime | None = None, status: str = JobStatus.QUEUED, note: str = "") -> bool:
    """Stage one job (the caller commits). False when that key was already queued."""
    try:
        with db.begin_nested():
            db.add(AgentJob(company_id=company_id, agent=agent, trigger=trigger, key=key, payload=payload or {},
                            status=status, run_after=run_after or _now(), note=note,
                            finished_at=_now() if status == JobStatus.DONE else None))
        return True
    except IntegrityError:
        return False


def _due_time(company: Company) -> tuple[str, bool]:
    """(today's date in the company's zone, whether its daily time has passed)."""
    local = _now().astimezone(ZoneInfo(company.time_zone))
    hour, minute = (int(x) for x in (company.agents_daily_time or "06:00").split(":"))
    return local.date().isoformat(), (local.hour, local.minute) >= (hour, minute)


def queue_daily() -> int:
    """Queue each active company's daily agents once their daily time has passed today."""
    agents = daily_agents()
    if not agents:
        return 0
    queued = 0
    with session_factory()() as db:
        for company in db.scalars(select(Company).where(Company.status == CompanyStatus.ACTIVE)).all():
            today, due = _due_time(company)
            if due:
                queued += sum(queue(db, company.id, a.name, "daily", f"daily:{today}") for a in agents)
        db.commit()
    return queued


def mark_daily_done(company_ids: list[int], note: str) -> int:
    """The demo reset made today's proposals itself: today's daily jobs count as done, so the runner
    never makes them a second time."""
    marked = 0
    with session_factory()() as db:
        for company in db.scalars(select(Company).where(Company.id.in_(company_ids))).all():
            today, _ = _due_time(company)
            for a in daily_agents():
                marked += queue(db, company.id, a.name, "daily", f"daily:{today}", status=JobStatus.DONE, note=note)
        db.commit()
    return marked


def run_now(company_id: int, agent: str, trigger: str, key: str) -> str:
    """Queue one job and run it at once, through the same path as any job (switches, autonomy, the
    run log, the time limit). For the demo reset, which runs while the runner is paused. Returns the
    run's status, or "" when that key was already used."""
    with session_factory()() as db:
        if not queue(db, company_id, agent, trigger, key):
            return ""
        job = db.scalar(select(AgentJob).where(AgentJob.company_id == company_id, AgentJob.agent == agent,
                                               AgentJob.key == key))
        job.status, job.claimed_at, job.attempts = JobStatus.RUNNING, _now(), 1
        db.commit()
        job_id = job.id
    return run_job(job_id)


# ------------------------------------------------------------------ claiming and running
def claim_next(now: datetime | None = None) -> int | None:
    """Claim the next due job; None when there is none. Safe with several app copies."""
    now = now or _now()
    with session_factory()() as db:
        job = db.scalar(select(AgentJob).where(AgentJob.status == JobStatus.QUEUED, AgentJob.run_after <= now)
                        .order_by(AgentJob.run_after, AgentJob.id).limit(1).with_for_update(skip_locked=True))
        if job is None:
            return None
        job.status, job.claimed_at, job.attempts = JobStatus.RUNNING, now, job.attempts + 1
        db.commit()
        return job.id


@dataclass
class _Outcome:
    status: str = RunStatus.DONE
    error: str = ""
    retry: bool = False


def _finish_job(job_id: int, outcome: _Outcome, proposals: list[int]) -> None:
    with session_factory()() as db:
        job = db.get(AgentJob, job_id)
        retry = outcome.retry and not proposals and job.attempts < MAX_TRIES
        if retry:
            job.status, job.run_after = JobStatus.QUEUED, _now() + RETRY_AFTER[job.attempts - 1]
        elif outcome.status in (RunStatus.STOPPED, RunStatus.OVER_BUDGET):
            job.status = JobStatus.SKIPPED
        else:
            job.status = JobStatus.DONE if outcome.status == RunStatus.DONE else JobStatus.FAILED
        job.last_error, job.finished_at = outcome.error[:2000], None if retry else _now()
        db.commit()


def _switched_off(company_id: int, agent: str) -> bool:
    """The agent's level for this company is off (agents/core/autonomy.py): the job doesn't run."""
    from app.agents.core import autonomy
    from app.services.policies import company_today
    from app.tenancy import scope_to_company
    with session_factory()() as db:
        scope_to_company(db, company_id)
        return autonomy.agent_level(db, agent, company_today(db, company_id)) == autonomy.OFF


def run_job(job_id: int) -> str:
    """Run one claimed job to its end. Returns the run's status."""
    from app.agents.model import ModelTimedOut, ProviderNotAllowed, QuotaReached, provider
    s = get_settings()
    with session_factory()() as db:
        job = db.get(AgentJob, job_id)
        company = db.get(Company, job.company_id)
        agent = AGENTS.get(job.agent)
        run_id = new_run_id(job.company_id, job.agent)
        base = {"version": agent.version if agent else "", "trigger": job.trigger, "job_id": job.id,
                "prompt_version": agent.prompt_version if agent else ""}
        name, model_name = provider()
        skip = ""
        if agent is None:
            outcome = _Outcome(RunStatus.FAILED, f"No agent called {job.agent}")
        elif why := stop_reason(db, job.company_id, job.agent):
            outcome, skip = _Outcome(RunStatus.STOPPED, why), why
        elif _switched_off(job.company_id, job.agent):
            why = "switched off for this company (Policies > Alerts and agents)"
            outcome, skip = _Outcome(RunStatus.STOPPED, why), why
        elif budget.over_limit(db, company):
            outcome, skip = _Outcome(RunStatus.OVER_BUDGET, "AI limit reached for this month"), "over budget"
        else:
            outcome = None
        payload, company_id, agent_name = dict(job.payload or {}), job.company_id, job.agent
    if outcome is not None:  # logged as a run that never started
        runs.start(company_id, run_id, agent_name, status=outcome.status, error=outcome.error, **base)
        _finish_job(job_id, outcome, [])
        if skip:
            logger.info("Agent job %s skipped: %s", job_id, skip)
        return outcome.status

    runs.start(company_id, run_id, agent_name, provider=name, model=model_name, **base)
    cancelled = threading.Event()
    held: dict = {}

    def work() -> None:
        try:
            with system_run(company_id, agent_name, agent.tools, run_id=run_id, seconds=s.agent_job_seconds,
                            cancelled=cancelled) as ctx:
                ctx.prompt_version = agent.prompt_version
                held["ctx"] = ctx
                agent.run(ctx, payload)
        except BaseException as exc:  # recorded as the run's outcome below
            held["exc"] = exc

    worker = threading.Thread(target=work, name=f"agent-job-{job_id}", daemon=True)
    worker.start()
    worker.join(s.agent_job_seconds)
    ctx = held.get("ctx")
    if worker.is_alive():
        cancelled.set()  # the run stops at its next step; nothing more is waited for
        outcome = _Outcome(RunStatus.FAILED, "timed out")
    elif "exc" in held:
        exc = held["exc"]
        if isinstance(exc, RunStopped):
            outcome = _Outcome(RunStatus.STOPPED, str(exc))
        elif isinstance(exc, RunTimedOut):
            outcome = _Outcome(RunStatus.FAILED, "timed out")
        elif isinstance(exc, QuotaReached):
            outcome = _Outcome(RunStatus.FAILED, "provider quota reached")
        elif isinstance(exc, ModelTimedOut):
            outcome = _Outcome(RunStatus.FAILED, "timed out: the AI model did not answer in time", retry=True)
        elif isinstance(exc, ProviderNotAllowed):
            outcome = _Outcome(RunStatus.FAILED, str(exc))
        else:
            outcome = _Outcome(RunStatus.FAILED, f"{type(exc).__name__}: {exc}", retry=_temporary(exc))
            if not outcome.retry:
                logger.error("Agent job %s failed", job_id, exc_info=exc)
    elif ctx is not None and ctx.ai_limit_reached:
        outcome = _Outcome(RunStatus.OVER_BUDGET, "AI limit reached for this month")
    else:
        outcome = _Outcome()
    proposals = runs.finish(company_id, run_id, outcome.status, outcome.error,
                            steps=list(ctx.steps) if ctx else [], read_untrusted=bool(ctx and ctx.read_untrusted))
    _finish_job(job_id, outcome, proposals)
    return outcome.status


# ------------------------------------------------------------------ stuck jobs and old traces
def reap_stuck(now: datetime | None = None) -> int:
    """End jobs left "running" past their time limit (the app stopped mid-run). Each is queued again
    only if its run saved no proposal and it has tries left."""
    now = now or _now()
    limit = timedelta(seconds=get_settings().agent_job_seconds) + STUCK_GRACE
    ended = 0
    with session_factory()() as db:
        stuck = db.scalars(select(AgentJob).where(AgentJob.status == JobStatus.RUNNING,
                                                  AgentJob.claimed_at < now - limit)).all()
        for job in stuck:
            run_ids = list(db.scalars(select(AgentRun.run_id).where(AgentRun.job_id == job.id,
                                                                    AgentRun.status == RunStatus.RUNNING)).all())
            db.execute(update(AgentRun).where(AgentRun.run_id.in_(run_ids)).values(
                status=RunStatus.FAILED, error="the app stopped mid-run", finished_at=now))
            db.commit()
            saved = any(runs.proposals_of(r) for r in run_ids)
            if not saved and job.attempts < MAX_TRIES:
                job.status, job.run_after = JobStatus.QUEUED, now
            else:
                job.status, job.finished_at = JobStatus.FAILED, now
            job.last_error = "the app stopped mid-run"
            ended += 1
        db.commit()
    if ended:
        logger.warning("Ended %d agent job(s) left running by a stopped app", ended)
    return ended


_purged_on: str = ""


def _purge_daily() -> None:
    global _purged_on
    today = _now().date().isoformat()
    if _purged_on != today:
        _purged_on = today
        n = runs.purge_old_steps(get_settings().agent_trace_days)
        if n:
            logger.info("Deleted %d agent tool trace rows older than %d days", n, get_settings().agent_trace_days)


# ------------------------------------------------------------------ one check, and the thread
def tick(max_jobs: int = 20) -> int:
    """One check. Returns how many jobs it ran."""
    with session_factory()() as db:
        off, paused = switches(db)
    if off or paused:
        return 0
    reap_stuck()
    queue_daily()
    _purge_daily()
    ran = 0
    while ran < max_jobs:
        with session_factory()() as db:
            if any(switches(db)):
                break  # switched off or paused mid-check: effective at once
        job_id = claim_next()
        if job_id is None:
            break
        run_job(job_id)
        ran += 1
    return ran


_worker: threading.Thread | None = None
_stopping = threading.Event()


def _run() -> None:
    while not _stopping.is_set():
        try:
            tick()
        except Exception:  # never let one bad check stop the runner
            logger.exception("Agent runner check failed")
        _stopping.wait(get_settings().agent_runner_check_seconds)


def start() -> None:
    """Start the runner thread (its first check, at once, catches up on missed and stuck jobs)."""
    global _worker
    if not get_settings().agent_runner_enabled or (_worker is not None and _worker.is_alive()):
        return
    _stopping.clear()
    _worker = threading.Thread(target=_run, name="agent-runner", daemon=True)
    _worker.start()


def stop() -> None:
    global _worker
    _stopping.set()
    if _worker is not None:
        _worker.join(timeout=5)
    _worker = None

