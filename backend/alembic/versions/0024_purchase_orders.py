"""purchase orders (Phase 3 Step 4)

* purchase_orders: number (unique per bill-to party), the bill-to party, status open / closed.
* purchase_order_versions: the PO's terms, one row per amendment (version 1 = as issued): cap type
  and values, start and end dates, the net terms and rate printed on the PO. Immutable: triggers
  make the database refuse UPDATE and DELETE (and TRUNCATE on PostgreSQL), as for policy_versions.
* purchase_order_documents: the PDF of each version, one per version.
* purchase_order_assignments: the assignments the PO covers; its cap is shared by all of them.
* po_flag_resolutions: a person's decision on a terms or rate mismatch, for exactly those values.
* Row-level security on the new tables, as in migration 0013. Foreign keys are RESTRICT.

Revision ID: 0024
Revises: 0023
Create Date: 2026-10-30 10:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0024'
down_revision: str | None = '0023'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('purchase_orders', 'purchase_order_versions', 'purchase_order_documents', 'purchase_order_assignments',
              'po_flag_resolutions')
VERSIONS = 'purchase_order_versions'


def _base() -> list:
    return [sa.Column('id', sa.Integer(), nullable=False), sa.Column('company_id', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id')]


def _po() -> list:
    return [sa.Column('purchase_order_id', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['purchase_order_id'], ['purchase_orders.id'], ondelete='RESTRICT')]


def _index(table: str, *columns: str) -> None:
    with op.batch_alter_table(table, schema=None) as batch_op:
        for column in columns:
            batch_op.create_index(batch_op.f(f'ix_{table}_{column}'), [column], unique=False)


def upgrade() -> None:
    op.create_table(
        'purchase_orders', *_base(),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('number', sa.String(length=100), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('created_by_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('open', 'closed')", name='ck_po_status'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.UniqueConstraint('party_id', 'number', name='uq_po_party_number'),
    )
    _index('purchase_orders', 'company_id', 'party_id')

    op.create_table(
        VERSIONS, *_base(), *_po(),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('cap_type', sa.String(length=10), nullable=False),
        sa.Column('cap_minutes', sa.Integer(), nullable=True),
        sa.Column('cap_cents', sa.Integer(), nullable=True),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=False),
        sa.Column('net_terms_days', sa.Integer(), nullable=True),
        sa.Column('rate_cents', sa.Integer(), nullable=True),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('created_by_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("cap_type IN ('hours', 'amount', 'both')", name='ck_po_cap_type'),
        sa.CheckConstraint("(cap_minutes IS NOT NULL) = (cap_type IN ('hours', 'both')) AND "
                           "(cap_cents IS NOT NULL) = (cap_type IN ('amount', 'both'))", name='ck_po_cap_values'),
        sa.CheckConstraint('cap_minutes IS NULL OR cap_minutes >= 0', name='ck_po_cap_minutes'),
        sa.CheckConstraint('cap_cents IS NULL OR cap_cents >= 0', name='ck_po_cap_cents'),
        sa.CheckConstraint('end_date >= start_date', name='ck_po_dates'),
        sa.CheckConstraint('version >= 1', name='ck_po_version_positive'),
        sa.UniqueConstraint('purchase_order_id', 'version', name='uq_po_version'),
    )
    _index(VERSIONS, 'company_id', 'purchase_order_id')

    op.create_table(
        'purchase_order_documents', *_base(), *_po(),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('file_key', sa.String(length=500), nullable=False),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('created_by_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('purchase_order_id', 'version', name='uq_po_document_version'),
    )
    _index('purchase_order_documents', 'company_id', 'purchase_order_id')

    op.create_table(
        'purchase_order_assignments', *_base(), *_po(),
        sa.Column('assignment_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id'], ondelete='RESTRICT'),
        sa.UniqueConstraint('purchase_order_id', 'assignment_id', name='uq_po_assignment'),
    )
    _index('purchase_order_assignments', 'company_id', 'purchase_order_id', 'assignment_id')

    op.create_table(
        'po_flag_resolutions', *_base(), *_po(),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('assignment_id', sa.Integer(), nullable=True),
        sa.Column('po_value', sa.Integer(), nullable=False),
        sa.Column('other_value', sa.Integer(), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('resolved_by_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('terms', 'rate')", name='ck_po_flag_kind'),
    )
    _index('po_flag_resolutions', 'company_id', 'purchase_order_id')

    if op.get_bind().dialect.name == 'postgresql':
        op.execute(
            f"CREATE OR REPLACE FUNCTION {VERSIONS}_immutable() RETURNS trigger AS $$ "
            f"BEGIN RAISE EXCEPTION '{VERSIONS} is append-only'; END; $$ LANGUAGE plpgsql"
        )
        op.execute(f"CREATE TRIGGER {VERSIONS}_no_change BEFORE UPDATE OR DELETE ON {VERSIONS} "
                   f"FOR EACH ROW EXECUTE FUNCTION {VERSIONS}_immutable()")
        op.execute(f"CREATE TRIGGER {VERSIONS}_no_truncate BEFORE TRUNCATE ON {VERSIONS} "
                   f"FOR EACH STATEMENT EXECUTE FUNCTION {VERSIONS}_immutable()")
        for table in NEW_TABLES:
            op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY company_isolation ON {table} USING ({RULE}) WITH CHECK ({RULE})')
    else:  # SQLite
        op.execute(f"CREATE TRIGGER {VERSIONS}_no_update BEFORE UPDATE ON {VERSIONS} "
                   f"BEGIN SELECT RAISE(ABORT, '{VERSIONS} is append-only'); END")
        op.execute(f"CREATE TRIGGER {VERSIONS}_no_delete BEFORE DELETE ON {VERSIONS} "
                   f"BEGIN SELECT RAISE(ABORT, '{VERSIONS} is append-only'); END")


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'DROP POLICY IF EXISTS company_isolation ON {table}')
        op.execute(f'DROP TRIGGER IF EXISTS {VERSIONS}_no_truncate ON {VERSIONS}')
        op.execute(f'DROP TRIGGER IF EXISTS {VERSIONS}_no_change ON {VERSIONS}')
        op.execute(f'DROP FUNCTION IF EXISTS {VERSIONS}_immutable()')
    for table in reversed(NEW_TABLES):
        op.drop_table(table)
