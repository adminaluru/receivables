"""payments (Phase 3 Step 8)

* payments: money received from a bill-to party (date, amount, currency, method, reference). Never
  edited: a mistake is voided with a reason and recorded again, the new one linked to the one it
  replaces. With the second-person check on, a payment waits as "awaiting check" (and a void as
  requested) until a different admin or owner confirms it.
* payment_allocations: how much of a payment settles which invoice. Pending ones (awaiting the
  check) count nowhere; removed ones are kept in the history.
* invoices.received_on: the day the client received the invoice, for "from receipt" terms (sets
  the due date).
* Row-level security on the new tables, as in migration 0013.

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-03 10:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0028'
down_revision: str | None = '0027'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('payments', 'payment_allocations')


def _base() -> list:
    return [sa.Column('id', sa.Integer(), nullable=False), sa.Column('company_id', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id')]


def _index(table: str, *columns: str) -> None:
    with op.batch_alter_table(table, schema=None) as batch_op:
        for column in columns:
            batch_op.create_index(batch_op.f(f'ix_{table}_{column}'), [column], unique=False)


def _when(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _text(name: str, length: int | None = None) -> sa.Column:
    kind = sa.Text() if length is None else sa.String(length=length)
    return sa.Column(name, kind, nullable=False, server_default='')


def upgrade() -> None:
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.add_column(sa.Column('received_on', sa.Date(), nullable=True))

    op.create_table(
        'payments', *_base(),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('received_on', sa.Date(), nullable=False),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('method', sa.String(length=10), nullable=False),
        _text('reference', 200),
        _text('note'),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('replaces_payment_id', sa.Integer(), nullable=True),
        sa.Column('recorded_by_id', sa.Integer(), nullable=True),
        _text('recorded_by_email', 255),
        _when('recorded_at', nullable=False),
        _text('confirmed_by_email', 255),
        _when('confirmed_at'),
        _text('void_reason'),
        sa.Column('void_requested_by_id', sa.Integer(), nullable=True),
        _text('void_requested_by_email', 255),
        _when('void_requested_at'),
        _text('voided_by_email', 255),
        _when('voided_at'),
        sa.CheckConstraint('amount_cents > 0', name='ck_payment_amount_positive'),
        sa.CheckConstraint("status IN ('awaiting_check', 'confirmed', 'void')", name='ck_payment_status'),
        sa.CheckConstraint("method IN ('ach', 'wire', 'check', 'card', 'other')", name='ck_payment_method'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['replaces_payment_id'], ['payments.id'], ondelete='RESTRICT'),
    )
    _index('payments', 'company_id', 'party_id', 'status', 'replaces_payment_id')

    op.create_table(
        'payment_allocations', *_base(),
        sa.Column('payment_id', sa.Integer(), nullable=False),
        sa.Column('invoice_id', sa.Integer(), nullable=False),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        _text('created_by_email', 255),
        _when('created_at', nullable=False),
        _text('confirmed_by_email', 255),
        _when('confirmed_at'),
        _text('removal_reason'),
        sa.Column('removal_requested_by_id', sa.Integer(), nullable=True),
        _text('removal_requested_by_email', 255),
        _when('removal_requested_at'),
        _text('removed_by_email', 255),
        _when('removed_at'),
        sa.CheckConstraint('amount_cents > 0', name='ck_allocation_amount_positive'),
        sa.CheckConstraint("status IN ('pending', 'active', 'removed')", name='ck_allocation_status'),
        sa.ForeignKeyConstraint(['payment_id'], ['payments.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='RESTRICT'),
    )
    _index('payment_allocations', 'company_id', 'payment_id', 'invoice_id')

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
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.drop_column('received_on')
