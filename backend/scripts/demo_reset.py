"""The public demo's reset: put the two fictional companies back as the seed made them — APP_ENV=demo only.

    python -m scripts.demo_reset            Reset once, now
    python -m scripts.demo_reset --nightly  Keep running: reset every night at DEMO_RESET_TIME (company time,
                                            America/Chicago), and at once if the seed companies are missing

The compose stack runs --nightly as its own service (demo-reset), the only one besides migrate that gets
the admin password. A reset is the seed's --reset: it deletes the seed companies, then seeds them again
with today's dates. It is not one transaction, so a reset that fails halfway can leave the demo half
seeded; it is retried every RETRY_MINUTES, up to RETRIES times, and then at the next night. Each run is
logged with what happened, never with a password.
"""
import argparse
import logging
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.config import get_settings
from app.db import session_factory, use_admin_login
from app.models import DEFAULT_TIME_ZONE, Company
from scripts import seed

RETRY_MINUTES = 15
RETRIES = 4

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


def seed_companies_present() -> bool:
    with session_factory()() as db:
        return db.scalar(select(Company.id).where(Company.slug.in_(seed.SEED_SLUGS))) is not None


def reset_once() -> bool:
    """One reset; True when it worked. Failures are logged, never raised, so the nightly loop keeps going."""
    started = time.monotonic()
    try:
        ok = seed.main(["--reset"]) == 0
    except Exception:
        logger.exception("Demo reset failed")
        return False
    if ok:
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
                present: Callable[[], bool], nights: int | None = None) -> None:
    """The --nightly loop. `nights` stops it after that many scheduled resets (tests); None = forever."""
    s, zone = get_settings(), ZoneInfo(DEFAULT_TIME_ZONE)
    if not present():
        logger.info("The seed companies are missing: seeding the demo now")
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
                present=seed_companies_present)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    use_admin_login()  # a person (or the reset service) on the server: the admin login
    sys.exit(main())
