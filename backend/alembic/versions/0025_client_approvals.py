"""client approvals and one-click approval links (Phase 3 Step 5)

* client_approvals: a client's approval of one assignment's hours over a date range, with the
  channel (email / signed timesheet / portal), status, the internal and client figures, the
  approver, reminder counters and timestamps.
* client_approval_days: the hours per day as internally approved when the request went out.
* client_approval_evidence: files backing an approval.
* approval_links: one-click links; only the token's SHA-256 is stored (unique).
* Row-level security on the new tables, as in migration 0013. Foreign keys are RESTRICT, except
  the per-day snapshot, which goes with its approval.

Revision ID: 0025
Revises: 0024
Create Date: 2026-10-30 14:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0025'
down_revision: str | None = '0024'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('client_approvals', 'client_approval_days', 'client_approval_evidence', 'approval_links')


def _base() -> list:
    return [sa.Column('id', sa.Integer(), nullable=False), sa.Column('company_id', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id')]


def _approval(ondelete: str = 'RESTRICT') -> list:
    return [sa.Column('client_approval_id', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['client_approval_id'], ['client_approvals.id'], ondelete=ondelete)]


def _index(table: str, *columns: str) -> None:
    with op.batch_alter_table(table, schema=None) as batch_op:
        for column in columns:
            batch_op.create_index(batch_op.f(f'ix_{table}_{column}'), [column], unique=False)


def _when(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        'client_approvals', *_base(),
        sa.Column('assignment_id', sa.Integer(), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('channel', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('internal_regular_minutes', sa.Integer(), nullable=False),
        sa.Column('internal_overtime_minutes', sa.Integer(), nullable=False),
        sa.Column('client_regular_minutes', sa.Integer(), nullable=True),
        sa.Column('client_overtime_minutes', sa.Integer(), nullable=True),
        sa.Column('approver_contact_id', sa.Integer(), nullable=True),
        sa.Column('approver_name', sa.String(length=200), nullable=False),
        sa.Column('approver_email', sa.String(length=255), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('requested_by_email', sa.String(length=255), nullable=False),
        _when('requested_at', nullable=False),
        sa.Column('reminders_sent', sa.Integer(), nullable=False),
        sa.Column('first_reminder_on', sa.Date(), nullable=True),
        _when('last_sent_at'), _when('received_at'), _when('confirmed_at'),
        sa.Column('confirmed_by_email', sa.String(length=255), nullable=False),
        _when('created_at', nullable=False), _when('updated_at', nullable=False),
        sa.CheckConstraint('end_date >= start_date', name='ck_client_approval_dates'),
        sa.CheckConstraint("channel IN ('email', 'signed_timesheet', 'portal')", name='ck_client_approval_channel'),
        sa.CheckConstraint("status IN ('requested', 'reminded', 'received', 'confirmed', 'disputed', 'withdrawn')",
                           name='ck_client_approval_status'),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['approver_contact_id'], ['party_contacts.id'], ondelete='RESTRICT'),
    )
    _index('client_approvals', 'company_id', 'assignment_id', 'status')

    op.create_table(
        'client_approval_days', *_base(), *_approval('CASCADE'),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('regular_minutes', sa.Integer(), nullable=False),
        sa.Column('overtime_minutes', sa.Integer(), nullable=False),
        sa.UniqueConstraint('client_approval_id', 'work_date', name='uq_client_approval_day'),
    )
    _index('client_approval_days', 'company_id', 'client_approval_id')

    op.create_table(
        'client_approval_evidence', *_base(), *_approval(),
        sa.Column('file_key', sa.String(length=500), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('mime_type', sa.String(length=100), nullable=False),
        sa.Column('uploaded_by_email', sa.String(length=255), nullable=False),
        _when('created_at', nullable=False),
    )
    _index('client_approval_evidence', 'company_id', 'client_approval_id')

    op.create_table(
        'approval_links', *_base(), *_approval(),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('client_email_id', sa.Integer(), nullable=True),
        _when('expires_at', nullable=False), _when('used_at'), _when('cancelled_at'),
        _when('created_at', nullable=False),
        sa.UniqueConstraint('token_hash', name='uq_approval_link_token'),
    )
    _index('approval_links', 'company_id', 'client_approval_id')

    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY company_isolation ON {table} USING ({RULE}) WITH CHECK ({RULE})')


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'DROP POLICY IF EXISTS company_isolation ON {table}')
    for table in reversed(NEW_TABLES):
        op.drop_table(table)
