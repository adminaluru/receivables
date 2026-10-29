"""parties, assignments, entry types, company time zone (Phase 2 foundations)

* parties: the companies a firm bills or works through: clients, prime vendors, sub-vendors and
  end-client references. parent_party_id links a vendor chain (the chain logic comes in Phase 3).
* assignments (minimal): an employee placed with a party, from a start date to an optional end
  date. One person may have overlapping assignments. Time entries link to them in Phase 3.
* time_entries.entry_type: work / holiday / time_off (default work). Billing overtime counts only
  work hours; pay is unchanged (D-18). One type per day for now (tracker P2-14).
* timesheet_submissions.holiday_minutes / time_off_minutes: frozen at submission like the other
  totals, so the approver sees them even after a send-back releases the days.
* companies.time_zone: the IANA zone all policy dates use. Existing companies get America/Chicago.
* Row-level security on both new tables, as in migration 0013.

Revision ID: 0018
Revises: 0017
Create Date: 2026-10-28 14:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0018'
down_revision: str | None = '0017'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('parties', 'assignments')


def upgrade() -> None:
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.add_column(sa.Column('time_zone', sa.String(length=64), server_default='America/Chicago',
                                      nullable=False))
    with op.batch_alter_table('time_entries', schema=None) as batch_op:
        batch_op.add_column(sa.Column('entry_type', sa.String(length=20), server_default='work', nullable=False))
    with op.batch_alter_table('timesheet_submissions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('holiday_minutes', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('time_off_minutes', sa.Integer(), server_default='0', nullable=False))

    op.create_table(
        'parties',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('type', sa.String(length=30), nullable=False),
        sa.Column('legal_name', sa.String(length=200), nullable=False),
        sa.Column('address', sa.Text(), nullable=False),
        sa.Column('parent_party_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("type IN ('client', 'prime_vendor', 'sub_vendor', 'end_client_reference')",
                           name='ck_party_type'),
        sa.CheckConstraint('parent_party_id IS NULL OR parent_party_id <> id', name='ck_party_not_own_parent'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['parent_party_id'], ['parties.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'name', name='uq_party_company_name'),
    )
    with op.batch_alter_table('parties', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_parties_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_parties_parent_party_id'), ['parent_party_id'], unique=False)

    op.create_table(
        'assignments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('start_date', sa.Date(), nullable=False),
        sa.Column('end_date', sa.Date(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('end_date IS NULL OR end_date >= start_date', name='ck_assignment_dates'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_assignments_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_assignments_user_id'), ['user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_assignments_party_id'), ['party_id'], unique=False)

    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY company_isolation ON {table} USING ({RULE}) WITH CHECK ({RULE})')


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'DROP POLICY IF EXISTS company_isolation ON {table}')
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_assignments_party_id'))
        batch_op.drop_index(batch_op.f('ix_assignments_user_id'))
        batch_op.drop_index(batch_op.f('ix_assignments_company_id'))
    op.drop_table('assignments')
    with op.batch_alter_table('parties', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_parties_parent_party_id'))
        batch_op.drop_index(batch_op.f('ix_parties_company_id'))
    op.drop_table('parties')
    with op.batch_alter_table('timesheet_submissions', schema=None) as batch_op:
        batch_op.drop_column('time_off_minutes')
        batch_op.drop_column('holiday_minutes')
    with op.batch_alter_table('time_entries', schema=None) as batch_op:
        batch_op.drop_column('entry_type')
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.drop_column('time_zone')
