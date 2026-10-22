"""timesheet return acknowledgement

* timesheet_submissions.acknowledged_at: when the user acknowledged the pop-up for a sent-back
  submission. Submissions sent back before this release are marked as acknowledged at the time
  they were decided, so only new send-backs pop up.

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-22 10:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0009'
down_revision: str | None = '0008'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('timesheet_submissions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('acknowledged_at', sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE timesheet_submissions SET acknowledged_at = COALESCE(decided_at, updated_at) "
               "WHERE status = 'returned'")


def downgrade() -> None:
    with op.batch_alter_table('timesheet_submissions', schema=None) as batch_op:
        batch_op.drop_column('acknowledged_at')
