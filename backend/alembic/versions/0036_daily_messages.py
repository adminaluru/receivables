"""combined daily message per client contact (Phase 6 Step 5b, P6-18)

* waiting_messages: the app's own client emails (approval reminders, accepted agent proposals)
  wait here for the daily send; at most one waiting item per dedupe key ("approval:12").
* parties.time_zone: the client's time zone for that send (NULL = the company's).
* companies.client_send_hour (default 9) and client_weekdays_only (default off: weekends allowed on
  purpose, owner 2026-11-12).
* client_emails.message_type may be "combined": the one email that gathers a contact's items.
* Row-level security on the new table, as in migration 0013.

Revision ID: 0036
Revises: 0035
Create Date: 2026-11-12 09:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = '0036'
down_revision: str | None = '0035'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
TYPES = "'po_request', 'approval_request', 'invoice_submission', 'payment_reminder'"
WAITING = "status = 'waiting' AND dedupe_key <> ''"


def _json():
    return sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')


def upgrade() -> None:
    with op.batch_alter_table('parties', schema=None) as batch_op:
        batch_op.add_column(sa.Column('time_zone', sa.String(length=64), nullable=True))
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.add_column(sa.Column('client_send_hour', sa.Integer(), nullable=False, server_default='9'))
        batch_op.add_column(sa.Column('client_weekdays_only', sa.Boolean(), nullable=False,
                                      server_default=sa.text('false')))
    with op.batch_alter_table('client_emails', schema=None) as batch_op:
        batch_op.drop_constraint('ck_client_email_message_type', type_='check')
        batch_op.create_check_constraint('ck_client_email_message_type', f"message_type IN ({TYPES}, 'combined')")

    op.create_table(
        'waiting_messages',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('source', sa.String(length=20), nullable=False),
        sa.Column('message_type', sa.String(length=30), nullable=False),
        sa.Column('related_kind', sa.String(length=40), nullable=False, server_default=''),
        sa.Column('related_id', sa.Integer(), nullable=True),
        sa.Column('proposal_id', sa.Integer(), nullable=True),
        sa.Column('dedupe_key', sa.String(length=80), nullable=False, server_default=''),
        sa.Column('to_contact_ids', _json(), nullable=False),
        sa.Column('subject', sa.String(length=300), nullable=False, server_default=''),
        sa.Column('body', sa.Text(), nullable=False, server_default=''),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False, server_default=''),
        sa.Column('tried_on', sa.Date(), nullable=True),
        sa.Column('held_until', sa.Date(), nullable=True),
        sa.Column('alerted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('client_email_ids', _json(), nullable=False),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('closed_by_email', sa.String(length=255), nullable=False, server_default=''),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint("status IN ('waiting', 'sent', 'dropped', 'cancelled')", name='ck_waiting_message_status'),
        sa.CheckConstraint("source IN ('automatic', 'agent')", name='ck_waiting_message_source'),
    )
    op.create_index('ix_waiting_messages_company_id', 'waiting_messages', ['company_id'])
    op.create_index('ix_waiting_messages_party_id', 'waiting_messages', ['party_id'])
    op.create_index('ix_waiting_messages_proposal_id', 'waiting_messages', ['proposal_id'])
    op.create_index('ix_waiting_messages_status', 'waiting_messages', ['status'])
    op.create_index('uq_waiting_message_dedupe', 'waiting_messages', ['company_id', 'dedupe_key'], unique=True,
                    postgresql_where=sa.text(WAITING), sqlite_where=sa.text(WAITING))

    if op.get_bind().dialect.name == 'postgresql':
        op.execute('ALTER TABLE waiting_messages ENABLE ROW LEVEL SECURITY')
        op.execute('ALTER TABLE waiting_messages FORCE ROW LEVEL SECURITY')
        op.execute(f'CREATE POLICY company_isolation ON waiting_messages USING ({RULE}) WITH CHECK ({RULE})')


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('DROP POLICY IF EXISTS company_isolation ON waiting_messages')
    op.drop_index('uq_waiting_message_dedupe', table_name='waiting_messages')
    op.drop_index('ix_waiting_messages_status', table_name='waiting_messages')
    op.drop_index('ix_waiting_messages_proposal_id', table_name='waiting_messages')
    op.drop_index('ix_waiting_messages_party_id', table_name='waiting_messages')
    op.drop_index('ix_waiting_messages_company_id', table_name='waiting_messages')
    op.drop_table('waiting_messages')
    op.execute("DELETE FROM client_emails WHERE message_type = 'combined'")
    with op.batch_alter_table('client_emails', schema=None) as batch_op:
        batch_op.drop_constraint('ck_client_email_message_type', type_='check')
        batch_op.create_check_constraint('ck_client_email_message_type', f"message_type IN ({TYPES})")
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.drop_column('client_weekdays_only')
        batch_op.drop_column('client_send_hour')
    with op.batch_alter_table('parties', schema=None) as batch_op:
        batch_op.drop_column('time_zone')
