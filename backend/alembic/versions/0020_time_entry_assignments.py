"""time entries per assignment (Phase 3 Step 1; tracker P2-14, P3-04)

* time_entries: the "one row per user per day" rule goes. A day may hold several entries, one per
  assignment and type: unique (user, day, assignment, type), with an empty assignment counted as
  one value (COALESCE in the index), so a day has at most one internal entry per type.
* time_entries.assignment_id: the client assignment the hours were worked on. NULL = internal work,
  or a day not assigned yet. RESTRICT: an assignment with hours is never deleted.
* time_entries.billable_override: NULL = follow policy (the default is never frozen into old rows);
  true / false = an admin's audited override.
* companies.assignment_cutoff_date: from this date, work entries need an assignment (unassigned ones
  are listed for an admin). Existing companies get the first day of the month this migration runs.
* Data: every existing day is already one entry. Days on or after the cutoff are linked to the
  user's assignment when exactly one was active that day; all other days stay unassigned. Days
  before the cutoff are left alone.

Back up the database before the app first starts on this version (it migrates at startup).
Downgrade restores the one-row-per-day rule, so it fails while any day holds several entries.

Revision ID: 0020
Revises: 0019
Create Date: 2026-10-29 12:00:00.000000
"""
from collections.abc import Sequence
from datetime import date

import sqlalchemy as sa
from alembic import op


revision: str = '0020'
down_revision: str | None = '0019'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SLOT_INDEX = 'uq_time_entry_slot'
_ACTIVE = ("a.user_id = time_entries.user_id AND a.start_date <= time_entries.work_date "
           "AND (a.end_date IS NULL OR a.end_date >= time_entries.work_date)")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        # Row-level security (0013) applies to the owner too; this transaction works on every company.
        op.execute("SELECT set_config('app.system', 'on', true)")

    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.add_column(sa.Column('assignment_cutoff_date', sa.Date(), nullable=True))
    op.execute(sa.text('UPDATE companies SET assignment_cutoff_date = :cutoff')
               .bindparams(cutoff=date.today().replace(day=1)))
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.alter_column('assignment_cutoff_date', existing_type=sa.Date(), nullable=False)

    with op.batch_alter_table('time_entries', schema=None) as batch_op:
        batch_op.add_column(sa.Column('assignment_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('billable_override', sa.Boolean(), nullable=True))
        batch_op.create_foreign_key('fk_time_entries_assignment_id', 'assignments', ['assignment_id'], ['id'],
                                    ondelete='RESTRICT')
        batch_op.create_index(batch_op.f('ix_time_entries_assignment_id'), ['assignment_id'], unique=False)
        batch_op.drop_constraint('uq_time_entry_user_day', type_='unique')
    op.execute(f'CREATE UNIQUE INDEX {SLOT_INDEX} ON time_entries '
               '(user_id, work_date, COALESCE(assignment_id, 0), entry_type)')

    op.execute(
        f"UPDATE time_entries SET assignment_id = (SELECT a.id FROM assignments a WHERE {_ACTIVE}) "
        "WHERE work_date >= (SELECT c.assignment_cutoff_date FROM companies c WHERE c.id = time_entries.company_id) "
        f"AND (SELECT COUNT(*) FROM assignments a WHERE {_ACTIVE}) = 1"
    )


def downgrade() -> None:
    op.execute(f'DROP INDEX {SLOT_INDEX}')
    with op.batch_alter_table('time_entries', schema=None) as batch_op:
        batch_op.create_unique_constraint('uq_time_entry_user_day', ['user_id', 'work_date'])
        batch_op.drop_index(batch_op.f('ix_time_entries_assignment_id'))
        batch_op.drop_constraint('fk_time_entries_assignment_id', type_='foreignkey')
        batch_op.drop_column('billable_override')
        batch_op.drop_column('assignment_id')
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.drop_column('assignment_cutoff_date')
