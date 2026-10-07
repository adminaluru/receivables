"""rate approval and activity log

* users: requested rates (waiting for admin approval) + the admin's last rejection comment.
* Existing rates were typed in by users themselves, never approved. They move to "requested",
  so the admin approves them once before they are used for pay. Already-submitted timesheets
  keep the pay frozen in them.
* activity_events: small usage log for the admin's Activity page.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-07 15:12:49.434879
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('activity_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('event', sa.String(length=50), nullable=False),
    sa.Column('detail', sa.Text(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('activity_events', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_activity_events_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_activity_events_event'), ['event'], unique=False)
        batch_op.create_index(batch_op.f('ix_activity_events_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('requested_hourly_rate_cents', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('requested_overtime_rate_cents', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('rate_requested_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('rate_admin_comment', sa.Text(), nullable=False, server_default=''))

    op.execute(
        "UPDATE users SET requested_hourly_rate_cents = hourly_rate_cents, "
        "requested_overtime_rate_cents = overtime_rate_cents, rate_requested_at = CURRENT_TIMESTAMP, "
        "hourly_rate_cents = NULL, overtime_rate_cents = NULL "
        "WHERE role = 'user' AND (hourly_rate_cents IS NOT NULL OR overtime_rate_cents IS NOT NULL)"
    )


def downgrade() -> None:
    # Put still-pending requests back as the user's rates (what the old version expects).
    op.execute(
        "UPDATE users SET hourly_rate_cents = requested_hourly_rate_cents, "
        "overtime_rate_cents = requested_overtime_rate_cents "
        "WHERE hourly_rate_cents IS NULL AND requested_hourly_rate_cents IS NOT NULL"
    )
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('rate_admin_comment')
        batch_op.drop_column('rate_requested_at')
        batch_op.drop_column('requested_overtime_rate_cents')
        batch_op.drop_column('requested_hourly_rate_cents')

    with op.batch_alter_table('activity_events', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_activity_events_user_id'))
        batch_op.drop_index(batch_op.f('ix_activity_events_event'))
        batch_op.drop_index(batch_op.f('ix_activity_events_created_at'))

    op.drop_table('activity_events')
