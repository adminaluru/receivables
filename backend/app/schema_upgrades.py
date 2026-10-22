"""LEGACY — used once, to adopt a database created before Alembic (see app/migrations.py).
New schema changes go in Alembic migrations (backend/alembic/versions), never here.

Additive upgrades for databases created by an earlier version of the app.

`Base.metadata.create_all()` creates missing TABLES but never changes existing ones. This module:
  * adds missing nullable / defaulted columns (with their foreign key, if any);
  * drops unique constraints that newer versions no longer want (PostgreSQL only);
  * back-fills data a new column needs.
Every step checks before acting, so it is idempotent and safe on every start, on PostgreSQL and
SQLite.
"""
import logging

from sqlalchemy import Column, Engine, inspect, select, text
from sqlalchemy.orm import Session, load_only

from app.models import Receipt, TimeEntry, TimesheetStatus, TimesheetSubmission, User

logger = logging.getLogger(__name__)

_ADDED_COLUMNS: list[Column] = [
    Receipt.__table__.c.submitted_at,
    User.__table__.c.hourly_rate_cents,
    User.__table__.c.overtime_rate_cents,
    TimeEntry.__table__.c.submission_id,
    TimesheetSubmission.__table__.c.first_day,
    TimesheetSubmission.__table__.c.last_day,
    TimesheetSubmission.__table__.c.days_worked,
    TimesheetSubmission.__table__.c.hourly_rate_cents,
    TimesheetSubmission.__table__.c.overtime_rate_cents,
    TimesheetSubmission.__table__.c.regular_pay_cents,
    TimesheetSubmission.__table__.c.overtime_pay_cents,
]

# (table, constraint) — a week used to allow only one submission; now it may have several.
_DROPPED_UNIQUE_CONSTRAINTS = [("timesheet_submissions", "uq_timesheet_submission_user_week")]


def _column_ddl(column: Column, engine: Engine) -> str:
    ddl = f'"{column.name}" {column.type.compile(dialect=engine.dialect)}'
    default = column.default.arg if column.default is not None and column.default.is_scalar else None
    if isinstance(default, int) and not isinstance(default, bool):
        ddl += f" DEFAULT {default}"  # existing rows get the default instead of NULL
    for fk in column.foreign_keys:
        ddl += f' REFERENCES "{fk.column.table.name}" ("{fk.column.name}")'
        if fk.ondelete:
            ddl += f" ON DELETE {fk.ondelete}"
    return ddl


def _add_columns(engine: Engine) -> None:
    inspector = inspect(engine)
    with engine.begin() as conn:
        for column in _ADDED_COLUMNS:
            table = column.table.name
            if column.name in {c["name"] for c in inspector.get_columns(table)}:
                continue
            conn.execute(text(f'ALTER TABLE "{table}" ADD COLUMN {_column_ddl(column, engine)}'))
            logger.info("Schema upgrade: added %s.%s", table, column.name)


def _drop_unique_constraints(engine: Engine) -> None:
    inspector = inspect(engine)
    with engine.begin() as conn:
        for table, name in _DROPPED_UNIQUE_CONSTRAINTS:
            if name not in {uc["name"] for uc in inspector.get_unique_constraints(table)}:
                continue
            if engine.dialect.name == "sqlite":
                logger.warning("Cannot drop %s on SQLite; recreate the database to allow several "
                               "timesheet submissions per week", name)
                continue
            conn.execute(text(f'ALTER TABLE "{table}" DROP CONSTRAINT "{name}"'))
            logger.info("Schema upgrade: dropped constraint %s.%s", table, name)


def _link_whole_week_submissions(engine: Engine) -> None:
    """Submissions made before days were linked covered their whole week. Link those days
    (and record the day range) once, so they stay locked and the rest of the week opens up."""
    # load_only: columns added by later Alembic migrations don't exist yet at this point.
    with Session(engine) as db:
        legacy = db.scalars(select(TimesheetSubmission).options(load_only(
            TimesheetSubmission.id, TimesheetSubmission.user_id, TimesheetSubmission.week_start,
            TimesheetSubmission.first_day, TimesheetSubmission.last_day, TimesheetSubmission.days_worked,
        )).where(
            TimesheetSubmission.status.in_((TimesheetStatus.SUBMITTED, TimesheetStatus.APPROVED)),
            TimesheetSubmission.first_day.is_(None),
        )).all()
        for submission in legacy:
            entries = db.scalars(select(TimeEntry).where(
                TimeEntry.user_id == submission.user_id,
                TimeEntry.week_start == submission.week_start,
                TimeEntry.minutes > 0,
                TimeEntry.submission_id.is_(None),
            ).order_by(TimeEntry.work_date)).all()
            if not entries:
                continue
            for entry in entries:
                entry.submission_id = submission.id
            submission.first_day = entries[0].work_date
            submission.last_day = entries[-1].work_date
            submission.days_worked = len(entries)
            logger.info("Schema upgrade: linked %d day(s) to timesheet submission %s", len(entries), submission.id)
        db.commit()


def upgrade_schema(engine: Engine) -> None:
    _add_columns(engine)
    _drop_unique_constraints(engine)
    _link_whole_week_submissions(engine)
