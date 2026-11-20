"""The public demo's reset: put the two fictional companies back as the seed made them — APP_ENV=demo only.

    python -m scripts.demo_reset            Reset once, now
    python -m scripts.demo_reset --nightly  Keep running: reset every night at DEMO_RESET_TIME (company time,
                                            America/Chicago); at once if the seed companies are missing,
                                            or if a nightly reset was missed while the machine was off

The compose stack runs --nightly as its own service (demo-reset), the only one besides migrate that gets
the admin password. A reset is the seed's --reset: it deletes the seed companies, then seeds them again
with today's dates. It is not one transaction, so a reset that fails halfway can leave the demo half
seeded; it is retried every RETRY_MINUTES, up to RETRIES times, and then at the next night. Each run is
logged with what happened, never with a password. The time of the last good reset is kept in a small
file in the app's local data folder (LAST_RESET_FILE, beside the receipt-review checkpoints; not an
upload, so not in storage), so a restart knows whether a night was missed.
"""
import argparse
import logging
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.db import session_factory, use_admin_login
from app.models import DEFAULT_TIME_ZONE, Company
from scripts import seed

RETRY_MINUTES = 15
RETRIES = 4
DATABASE_WAIT_SECONDS = 300  # after a restart, PostgreSQL may still be starting up
LAST_RESET_FILE = "demo-last-reset.txt"

logger = logging.getLogger("demo_reset")


def next_reset(now: datetime, at: str, zone: ZoneInfo) -> datetime:
    """The next `at` ("HH:MM") o'clock in `zone` strictly after `now` (timezone-aware). On the night the
    clocks change, a time that does not exist (02:30 in spring) runs an hour later and one that exists
    twice (01:30 in autumn) runs once, the first time."""
    hour, minute = (int(part) for part in at.split(":"))
    local = now.astimezone(zone)
    for days in (0, 1, 2):
        day = local.date() + timedelta(days=days)
        candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone, fold=0)
        candidate = candidate.astimezone(timezone.utc).astimezone(zone)  # a time the clock change skips moves on
        if candidate > local:
            return candidate
    raise AssertionError("unreachable: tomorrow's reset is always after now")


def last_scheduled(now: datetime, at: str, zone: ZoneInfo) -> datetime:
    """The most recent `at` o'clock at or before `now`: the reset that should already have happened."""
    return next_reset(now - timedelta(days=1), at, zone)


def _last_reset_path() -> Path:
    return get_settings().checkpoint_db_path.parent / LAST_RESET_FILE


def read_last_reset() -> datetime | None:
    try:
        return datetime.fromisoformat(_last_reset_path().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None  # never reset here yet (or the file is damaged): treated as a missed reset


def write_last_reset(when: datetime) -> None:
    _last_reset_path().write_text(when.isoformat(), encoding="utf-8")


def seed_companies_present() -> bool:
    with session_factory()() as db:
        return db.scalar(select(Company.id).where(Company.slug.in_(seed.SEED_SLUGS))) is not None


def wait_for_database(present: Callable[[], bool], sleep: Callable[[float], None]) -> bool:
    """Whether the seed companies exist, asked until the database answers. After a restart PostgreSQL
    can take a while ("the database system is starting up"); give up after DATABASE_WAIT_SECONDS."""
    waited = 0
    while True:
        try:
            return present()
        except SQLAlchemyError:
            if waited >= DATABASE_WAIT_SECONDS:
                raise
            if waited == 0:
                logger.info("Waiting for the database to start")
            sleep(5)
            waited += 5


def _pause_runner(paused: bool) -> None:
    """The agent runner waits while the demo is reset (Phase 6 Step 5): a flag in the database it reads
    on every check. Never raises: a reset must not fail because of it."""
    try:
        from app.services import agent_controls
        with session_factory()() as db:
            agent_controls.set_platform_switch(db, runner_paused=paused, by="demo reset")
    except Exception:
        logger.exception("Could not %s the agent runner", "pause" if paused else "resume")


def _seed_company_ids() -> list[int]:
    with session_factory()() as db:
        return list(db.scalars(select(Company.id).where(Company.slug.in_(seed.SEED_SLUGS))
                               .order_by(Company.id)).all())


def run_agents(ids: list[int]) -> dict[int, dict[str, str]]:
    """The reset runs the real daily agents for the seed companies (owner 2026-11-19: the Deadline guard
    proposes in the two fictional companies), through the runner's own path, while the runner is paused.
    In the demo the Deadline guard writes standard wording only. A failed run is logged and shown on the
    Agent suggestions page (its notes); it never fails the reset: the demo works without flags.
    Returns {company id: {agent: run status}}."""
    import app.agents.deadline_guard.agent  # noqa: F401  (registers it: this script never imports app.main)
    from app.agents.core import runner
    from app.agents.core.agents import daily_agents
    key = f"demo-reset:{datetime.now(timezone.utc).isoformat(timespec='seconds')}"
    out: dict[int, dict[str, str]] = {}
    for company_id in ids:
        for agent in daily_agents():
            try:
                status = runner.run_now(company_id, agent.name, "demo_reset", key)
            except Exception:
                logger.exception("The demo reset's %s run failed for company %s", agent.name, company_id)
                status = "failed"
            if status != "done":
                logger.error("The demo reset's %s run for company %s ended %s", agent.name, company_id, status or "unrun")
            out.setdefault(company_id, {})[agent.name] = status
    return out


def _agents_after_seed() -> None:
    """Run today's agents for the seed companies, then count today's daily jobs as done, so the runner
    never runs them a second time."""
    try:
        from app.agents.core import runner
        ids = _seed_company_ids()
        run_agents(ids)
        runner.mark_daily_done(ids, note="run by the demo reset")
    except Exception:
        logger.exception("Could not run or mark today's agent jobs")


def reset_once() -> bool:
    """One reset; True when it worked. Failures are logged, never raised, so the nightly loop keeps going."""
    started = time.monotonic()
    _pause_runner(True)
    try:
        ok = seed.main(["--reset"]) == 0
        if ok:
            _agents_after_seed()
    except Exception:
        logger.exception("Demo reset failed")
        return False
    finally:
        _pause_runner(False)
    if ok:
        write_last_reset(datetime.now(timezone.utc))
        logger.info("Demo reset done in %.0f s", time.monotonic() - started)
    else:
        logger.error("Demo reset refused or failed (see the lines above); the demo data may be incomplete")
    return ok


def reset_with_retries(reset: Callable[[], bool], sleep: Callable[[float], None]) -> bool:
    for attempt in range(1 + RETRIES):
        if reset():
            return True
        if attempt < RETRIES:
            logger.warning("Trying the demo reset again in %d minutes (%d of %d)", RETRY_MINUTES, attempt + 1, RETRIES)
            sleep(RETRY_MINUTES * 60)
    logger.error("The demo reset failed %d times; next try at the next nightly reset", 1 + RETRIES)
    return False


def run_nightly(*, now: Callable[[], datetime], sleep: Callable[[float], None], reset: Callable[[], bool],
                present: Callable[[], bool], last_reset: Callable[[], datetime | None],
                nights: int | None = None) -> None:
    """The --nightly loop. `nights` stops it after that many scheduled resets (tests); None = forever."""
    s, zone = get_settings(), ZoneInfo(DEFAULT_TIME_ZONE)
    if not wait_for_database(present, sleep):
        logger.info("The seed companies are missing: seeding the demo now")
        reset_with_retries(reset, sleep)
    else:
        previous, due = last_reset(), last_scheduled(now(), s.demo_reset_time, zone)
        if previous is None or previous < due:
            logger.info("The nightly reset of %s was missed (the machine was off?): resetting now",
                        due.isoformat(timespec="minutes"))
            reset_with_retries(reset, sleep)
    done = 0
    while nights is None or done < nights:
        due = next_reset(now(), s.demo_reset_time, zone)
        logger.info("Next demo reset: %s", due.isoformat(timespec="minutes"))
        while (wait := (due - now()).total_seconds()) > 0:
            sleep(min(wait, 3600))  # in steps, so a laptop that slept catches up within the hour
        reset_with_retries(reset, sleep)
        done += 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reset the public demo's fictional companies (APP_ENV=demo only).")
    parser.add_argument("--nightly", action="store_true", help="keep running and reset every night at DEMO_RESET_TIME")
    args = parser.parse_args(argv)
    if not get_settings().is_demo:
        print("This only runs when APP_ENV=demo. Nothing was changed. (On the laptop: python -m scripts.seed --reset)")
        return 1
    if not args.nightly:
        return 0 if reset_once() else 1
    run_nightly(now=lambda: datetime.now(ZoneInfo(DEFAULT_TIME_ZONE)), sleep=time.sleep, reset=reset_once,
                present=seed_companies_present, last_reset=read_last_reset)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    use_admin_login()  # a person (or the reset service) on the server: the admin login
    sys.exit(main())
