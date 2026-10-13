"""admin submission notifications

* users.notify_timesheets / users.notify_expenses: whether an admin is emailed when an employee
  submits a timesheet / expenses. Set by the super admin; off for everyone to start with.

Revision ID: 0007
Revises: 0006
Create Date: 2026-10-13 17:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('notify_timesheets', sa.Boolean(), server_default=sa.text('false'), nullable=False))
        batch_op.add_column(sa.Column('notify_expenses', sa.Boolean(), server_default=sa.text('false'), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('notify_expenses')
        batch_op.drop_column('notify_timesheets')
