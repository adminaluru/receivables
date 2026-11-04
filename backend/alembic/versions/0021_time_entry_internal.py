"""time_entries.internal: "Internal" stored explicitly (Phase 3 Step 1)

* time_entries.internal: true = internal work, chosen by the employee or set by an admin. An entry
  with no assignment and internal = false is "not assigned yet": only those are listed under
  Hours without a client. A check keeps internal entries free of an assignment.
* The one-entry-per-slot index (0020) is dropped and recreated around the change: SQLite's batch
  mode rebuilds the table and would otherwise lose it, as it is an expression index.
* Existing rows stay internal = false (not assigned yet). Days before the company's cutoff date
  are never listed anyway, and neither are days on which the person had no assignment.

Revision ID: 0021
Revises: 0020
Create Date: 2026-10-29 18:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

SLOT_INDEX = 'uq_time_entry_slot'
SLOT_COLUMNS = '(user_id, work_date, COALESCE(assignment_id, 0), entry_type)'


revision: str = '0021'
down_revision: str | None = '0020'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(f'DROP INDEX {SLOT_INDEX}')
    with op.batch_alter_table('time_entries', schema=None) as batch_op:
        batch_op.add_column(sa.Column('internal', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.create_check_constraint('ck_time_entry_internal_no_assignment',
                                         'NOT (internal AND assignment_id IS NOT NULL)')
    op.execute(f'CREATE UNIQUE INDEX {SLOT_INDEX} ON time_entries {SLOT_COLUMNS}')


def downgrade() -> None:
    op.execute(f'DROP INDEX {SLOT_INDEX}')
    with op.batch_alter_table('time_entries', schema=None) as batch_op:
        batch_op.drop_constraint('ck_time_entry_internal_no_assignment', type_='check')
        batch_op.drop_column('internal')
    op.execute(f'CREATE UNIQUE INDEX {SLOT_INDEX} ON time_entries {SLOT_COLUMNS}')
