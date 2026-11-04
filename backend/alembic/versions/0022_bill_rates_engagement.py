"""bill rates and engagement type on assignments (Phase 3 Step 2)

* assignment_bill_rates: what the client is billed per hour on an assignment, in cents, from a
  date. The rate on a day is the row with the latest effective_from on or before it; a correction
  is a new row on the same date (the later row wins), so history is never edited. Immutable:
  triggers make the database refuse UPDATE and DELETE (and TRUNCATE on PostgreSQL), as for
  policy_versions. The author is copied in as plain values. The assignment foreign key is RESTRICT.
* assignments.engagement_type: w2 / c2c / 1099, recorded only (no behaviour depends on it yet).
  NULL = not set: existing assignments stay so until an admin edits them.
* assignments.pay_to_party_id: for C2C, the sub-vendor paid for the work. RESTRICT.
* Row-level security on the new table, as in migration 0013. Pay is unchanged (D-18).

Revision ID: 0022
Revises: 0021
Create Date: 2026-10-29 20:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0022'
down_revision: str | None = '0021'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")


def upgrade() -> None:
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('engagement_type', sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column('pay_to_party_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_assignments_pay_to_party_id', 'parties', ['pay_to_party_id'], ['id'],
                                    ondelete='RESTRICT')
        batch_op.create_index(batch_op.f('ix_assignments_pay_to_party_id'), ['pay_to_party_id'], unique=False)
        batch_op.create_check_constraint('ck_assignment_engagement_type',
                                         "engagement_type IS NULL OR engagement_type IN ('w2', 'c2c', '1099')")
        batch_op.create_check_constraint('ck_assignment_pay_to_only_c2c',
                                         "pay_to_party_id IS NULL OR engagement_type = 'c2c'")

    op.create_table(
        'assignment_bill_rates',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('assignment_id', sa.Integer(), nullable=False),
        sa.Column('rate_cents', sa.Integer(), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('created_by_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('rate_cents > 0', name='ck_bill_rate_positive'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('assignment_bill_rates', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_assignment_bill_rates_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_assignment_bill_rates_assignment_id'), ['assignment_id'], unique=False)

    if op.get_bind().dialect.name == 'postgresql':
        op.execute(
            "CREATE OR REPLACE FUNCTION assignment_bill_rates_immutable() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'assignment_bill_rates is append-only'; END; $$ LANGUAGE plpgsql"
        )
        op.execute("CREATE TRIGGER assignment_bill_rates_no_change BEFORE UPDATE OR DELETE ON assignment_bill_rates "
                   "FOR EACH ROW EXECUTE FUNCTION assignment_bill_rates_immutable()")
        op.execute("CREATE TRIGGER assignment_bill_rates_no_truncate BEFORE TRUNCATE ON assignment_bill_rates "
                   "FOR EACH STATEMENT EXECUTE FUNCTION assignment_bill_rates_immutable()")
        op.execute('ALTER TABLE assignment_bill_rates ENABLE ROW LEVEL SECURITY')
        op.execute('ALTER TABLE assignment_bill_rates FORCE ROW LEVEL SECURITY')
        op.execute(f'CREATE POLICY company_isolation ON assignment_bill_rates USING ({RULE}) WITH CHECK ({RULE})')
    else:  # SQLite
        op.execute("CREATE TRIGGER assignment_bill_rates_no_update BEFORE UPDATE ON assignment_bill_rates "
                   "BEGIN SELECT RAISE(ABORT, 'assignment_bill_rates is append-only'); END")
        op.execute("CREATE TRIGGER assignment_bill_rates_no_delete BEFORE DELETE ON assignment_bill_rates "
                   "BEGIN SELECT RAISE(ABORT, 'assignment_bill_rates is append-only'); END")


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('DROP POLICY IF EXISTS company_isolation ON assignment_bill_rates')
        op.execute('DROP TRIGGER IF EXISTS assignment_bill_rates_no_truncate ON assignment_bill_rates')
        op.execute('DROP TRIGGER IF EXISTS assignment_bill_rates_no_change ON assignment_bill_rates')
        op.execute('DROP FUNCTION IF EXISTS assignment_bill_rates_immutable()')
    with op.batch_alter_table('assignment_bill_rates', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_assignment_bill_rates_assignment_id'))
        batch_op.drop_index(batch_op.f('ix_assignment_bill_rates_company_id'))
    op.drop_table('assignment_bill_rates')
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.drop_constraint('ck_assignment_pay_to_only_c2c', type_='check')
        batch_op.drop_constraint('ck_assignment_engagement_type', type_='check')
        batch_op.drop_index(batch_op.f('ix_assignments_pay_to_party_id'))
        batch_op.drop_constraint('fk_assignments_pay_to_party_id', type_='foreignkey')
        batch_op.drop_column('pay_to_party_id')
        batch_op.drop_column('engagement_type')
