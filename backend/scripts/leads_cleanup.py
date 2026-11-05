"""Delete landing-page leads older than the privacy notice allows — run on the server, from the backend folder.

    python -m scripts.leads_cleanup --dry-run    List what would be deleted; change nothing
    python -m scripts.leads_cleanup              Delete them

The privacy notice promises form submissions are kept "for up to 12 months after our last contact".
No contact date is recorded, so a lead is kept for RETENTION_MONTHS after it was submitted: never
longer than promised. The app's own database login may only insert leads (migration 0017), so this
runs on the admin login. Run it monthly by hand until hosting schedules it (tracker UI-07).
Leads belong to no company, so there is no company audit trail: each run prints and logs its count.
"""
import argparse
import calendar
import logging
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import admin_engine, use_admin_login
from app.models import Lead

RETENTION_MONTHS = 12

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OldLead:
    id: int
    kind: str
    created_at: datetime


def cutoff(now: datetime) -> datetime:
    """The same day and time RETENTION_MONTHS earlier (a day the month lacks becomes its last day)."""
    year, month = divmod(now.year * 12 + now.month - 1 - RETENTION_MONTHS, 12)
    return now.replace(year=year, month=month + 1, day=min(now.day, calendar.monthrange(year, month + 1)[1]))


def delete_old(now: datetime | None = None, dry_run: bool = False) -> list[OldLead]:
    """The leads submitted before the cutoff; deleted unless `dry_run`."""
    before = cutoff(now or datetime.now(timezone.utc))
    with admin_engine() as engine, Session(engine) as db:
        old = [OldLead(i, k, t) for i, k, t in db.execute(
            select(Lead.id, Lead.kind, Lead.created_at).where(Lead.created_at < before).order_by(Lead.id))]
        if old and not dry_run:
            db.execute(delete(Lead).where(Lead.id.in_([o.id for o in old])))
            db.commit()
    if not dry_run:
        logger.info("Deleted %d lead(s) submitted before %s", len(old), before.date())
    return old


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=f"Delete leads older than {RETENTION_MONTHS} months (server only).")
    parser.add_argument("--dry-run", action="store_true", help="list what would be deleted; change nothing")
    args = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    old = delete_old(now, args.dry_run)
    verb = "Would delete" if args.dry_run else "Deleted"
    print(f"{verb} {len(old)} lead(s) submitted before {cutoff(now).date()} ({RETENTION_MONTHS} months).")
    for lead in old:
        print(f"  #{lead.id}  {lead.kind:9} {lead.created_at:%Y-%m-%d}")
    return 0


if __name__ == "__main__":
    use_admin_login()  # a person on the server: the admin login, not the app's restricted one
    sys.exit(main())
