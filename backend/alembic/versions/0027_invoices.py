"""invoices (Phase 3 Step 7)

* invoices: one per bill-to party, billing period and PO (or no PO), plus supplementary ones for
  hours released later. Number, invoice date and due date are set at submission; the seller and
  bill-to details, PO number and terms are copied in then.
* invoice_lines: hours per consultant, kind and rate, or one billable expense; held lines (above a
  PO cap) are shown, never billed. invoice_line_days: the minutes each hours line bills per day, so
  an hour is billed once.
* invoice_submissions: every submission (number, dates, channel, reference, the exact PDF, the
  client's answer). invoice_number_counters: the last number per year, locked when allocating.
  invoice_events: the invoice's timeline.
* companies: legal_name, address, second_person_check, and encrypted bank details (7b).
* email_outbox: attachment_key / attachment_name, so an invoice email carries its stored PDF (7b).
* Row-level security on the new tables, as in migration 0013.

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-02 15:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0027'
down_revision: str | None = '0026'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('invoices', 'invoice_lines', 'invoice_line_days', 'invoice_submissions', 'invoice_number_counters',
              'invoice_events')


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
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.add_column(_text('legal_name', 200))
        batch_op.add_column(_text('address'))
        batch_op.add_column(sa.Column('second_person_check', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(_text('bank_details_encrypted'))
        batch_op.add_column(_text('bank_last4', 4))
        batch_op.add_column(_when('bank_changed_at'))
        batch_op.add_column(_text('bank_changed_by_email', 255))
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.add_column(_text('attachment_key', 500))
        batch_op.add_column(_text('attachment_name', 200))

    op.create_table(
        'invoices', *_base(),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('purchase_order_id', sa.Integer(), nullable=True),
        sa.Column('period_start', sa.Date(), nullable=False),
        sa.Column('period_end', sa.Date(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('number', sa.String(length=60), nullable=True),
        sa.Column('invoice_date', sa.Date(), nullable=True),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('total_cents', sa.Integer(), nullable=False),
        sa.Column('supplements_invoice_id', sa.Integer(), nullable=True),
        sa.Column('partial', sa.Boolean(), nullable=False),
        sa.Column('partial_reason', sa.Text(), nullable=False),
        sa.Column('prepared_by_id', sa.Integer(), nullable=True),
        sa.Column('prepared_by_email', sa.String(length=255), nullable=False),
        sa.Column('seller_name', sa.String(length=200), nullable=False),
        sa.Column('seller_address', sa.Text(), nullable=False),
        sa.Column('buyer_name', sa.String(length=200), nullable=False),
        sa.Column('buyer_address', sa.Text(), nullable=False),
        sa.Column('po_number', sa.String(length=100), nullable=False),
        sa.Column('terms_text', sa.String(length=100), nullable=False),
        _when('created_at', nullable=False), _when('updated_at', nullable=False),
        sa.CheckConstraint('period_end >= period_start', name='ck_invoice_period'),
        sa.CheckConstraint("status IN ('draft', 'ready', 'submitted', 'accepted', 'paid', 'void')",
                           name='ck_invoice_status'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['purchase_order_id'], ['purchase_orders.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['supplements_invoice_id'], ['invoices.id'], ondelete='RESTRICT'),
        sa.UniqueConstraint('company_id', 'number', name='uq_invoice_number'),
    )
    _index('invoices', 'company_id', 'party_id', 'purchase_order_id', 'status', 'supplements_invoice_id')

    op.create_table(
        'invoice_lines', *_base(),
        sa.Column('invoice_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('assignment_id', sa.Integer(), nullable=False),
        sa.Column('description', sa.String(length=300), nullable=False),
        sa.Column('minutes', sa.Integer(), nullable=False),
        sa.Column('rate_cents', sa.Numeric(precision=14, scale=4), nullable=True),
        sa.Column('amount_cents', sa.Integer(), nullable=False),
        sa.Column('held', sa.Boolean(), nullable=False),
        sa.Column('receipt_id', sa.Integer(), nullable=True),
        sa.Column('cost_cents', sa.Integer(), nullable=False),
        sa.Column('markup_pct', sa.String(length=12), nullable=False),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['receipt_id'], ['receipts.id'], ondelete='RESTRICT'),
    )
    _index('invoice_lines', 'company_id', 'invoice_id', 'assignment_id', 'receipt_id')

    op.create_table(
        'invoice_line_days', *_base(),
        sa.Column('invoice_line_id', sa.Integer(), nullable=False),
        sa.Column('assignment_id', sa.Integer(), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('minutes', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['invoice_line_id'], ['invoice_lines.id'], ondelete='CASCADE'),
    )
    _index('invoice_line_days', 'company_id', 'invoice_line_id', 'assignment_id')

    op.create_table(
        'invoice_submissions', *_base(),
        sa.Column('invoice_id', sa.Integer(), nullable=False),
        sa.Column('attempt', sa.Integer(), nullable=False),
        sa.Column('number', sa.String(length=60), nullable=False),
        sa.Column('invoice_date', sa.Date(), nullable=False),
        sa.Column('due_date', sa.Date(), nullable=True),
        sa.Column('total_cents', sa.Integer(), nullable=False),
        sa.Column('channel', sa.String(length=10), nullable=False),
        sa.Column('reference', sa.String(length=200), nullable=False),
        sa.Column('submitted_by_id', sa.Integer(), nullable=True),
        sa.Column('submitted_by_email', sa.String(length=255), nullable=False),
        _when('submitted_at', nullable=False),
        sa.Column('pdf_key', sa.String(length=500), nullable=False),
        sa.Column('pdf_sha256', sa.String(length=64), nullable=False),
        sa.Column('bank_confirmed', sa.Boolean(), nullable=False),
        sa.Column('outcome', sa.String(length=10), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('number_voided', sa.Boolean(), nullable=False),
        sa.Column('decided_by_email', sa.String(length=255), nullable=False),
        _when('decided_at'),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='RESTRICT'),
    )
    _index('invoice_submissions', 'company_id', 'invoice_id')

    op.create_table(
        'invoice_number_counters', *_base(),
        sa.Column('year', sa.Integer(), nullable=False),
        sa.Column('last_seq', sa.Integer(), nullable=False),
        sa.UniqueConstraint('company_id', 'year', name='uq_invoice_counter_year'),
    )
    _index('invoice_number_counters', 'company_id')

    op.create_table(
        'invoice_events', *_base(),
        sa.Column('invoice_id', sa.Integer(), nullable=False),
        sa.Column('actor_email', sa.String(length=255), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        _when('created_at', nullable=False),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='CASCADE'),
    )
    _index('invoice_events', 'company_id', 'invoice_id')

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
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.drop_column('attachment_name')
        batch_op.drop_column('attachment_key')
    with op.batch_alter_table('companies', schema=None) as batch_op:
        for column in ('bank_changed_by_email', 'bank_changed_at', 'bank_last4', 'bank_details_encrypted',
                       'second_person_check', 'address', 'legal_name'):
            batch_op.drop_column(column)
