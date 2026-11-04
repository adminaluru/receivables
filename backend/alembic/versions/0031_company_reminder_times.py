"""each company's own reminder times (Phase 3 Step 11, P2-13)

* companies.timesheet_reminder_days / timesheet_reminder_hour and admin_digest_days /
  admin_digest_hour: when the employees' timesheet reminder and the admins' summary go out, in the
  company's own time zone. Set by the owner and admins on Admin › Reminders.
* Every existing company starts from the current .env values (TIMESHEET_REMINDER_DAYS/HOUR,
  ADMIN_DIGEST_DAYS/HOUR), so nothing changes on the day of the upgrade except the time zone.
* REMINDER_TIMEZONE is retired. Each company keeps its own time zone (it also drives invoice and
  due dates, so it is never changed here); a company whose zone differs from REMINDER_TIMEZONE is
  logged, because its reminders now go out at that hour in its own zone.

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-04 12:00:00.000000
"""
import logging
import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from dotenv import dotenv_values

from app.config import ENV_FILE, day_codes, get_settings


revision: str = '0031'
down_revision: str | None = '0030'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.0031")


def _old_reminder_zone() -> str:
    """REMINDER_TIMEZONE as the app last used it (environment first, then .env), default Central."""
    value = os.environ.get("REMINDER_TIMEZONE") or (dotenv_values(ENV_FILE).get("REMINDER_TIMEZONE")
                                                     if ENV_FILE.is_file() else None)
    return (value or "America/Chicago").strip()


def upgrade() -> None:
    with op.batch_alter_table("companies") as batch:
        batch.add_column(sa.Column("timesheet_reminder_days", sa.String(30), nullable=False, server_default="thu,fri"))
        batch.add_column(sa.Column("timesheet_reminder_hour", sa.Integer(), nullable=False, server_default="9"))
        batch.add_column(sa.Column("admin_digest_days", sa.String(30), nullable=False, server_default="fri,sat,sun"))
        batch.add_column(sa.Column("admin_digest_hour", sa.Integer(), nullable=False, server_default="9"))

    s = get_settings()
    conn = op.get_bind()
    conn.execute(sa.text("UPDATE companies SET timesheet_reminder_days = :td, timesheet_reminder_hour = :th, "
                         "admin_digest_days = :dd, admin_digest_hour = :dh"),
                 {"td": day_codes(s.timesheet_reminder_days), "th": s.timesheet_reminder_hour,
                  "dd": day_codes(s.admin_digest_days), "dh": s.admin_digest_hour})

    old_zone = _old_reminder_zone()
    for name, zone in conn.execute(sa.text("SELECT name, time_zone FROM companies WHERE time_zone <> :z ORDER BY name"),
                                   {"z": old_zone}):
        logger.warning("%s: reminders now go out in its own time zone %s (were %s)", name, zone, old_zone)


def downgrade() -> None:
    with op.batch_alter_table("companies") as batch:
        batch.drop_column("admin_digest_hour")
        batch.drop_column("admin_digest_days")
        batch.drop_column("timesheet_reminder_hour")
        batch.drop_column("timesheet_reminder_days")
