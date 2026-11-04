"""receipts: reimbursable or billable to a client (Phase 3 Step 6)

* receipts.expense_kind: 'reimbursable' (reimbursed to the employee only) or 'billable'
  (reimbursed AND billed to the client). Existing receipts become reimbursable.
* receipts.bill_assignment_id: the assignment whose client is billed. A check keeps it set exactly
  when the receipt is billable.

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-02 12:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0026'
down_revision: str | None = '0025'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('receipts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('expense_kind', sa.String(length=20), server_default='reimbursable',
                                      nullable=False))
        batch_op.add_column(sa.Column('bill_assignment_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_receipts_bill_assignment_id', 'assignments', ['bill_assignment_id'], ['id'],
                                    ondelete='RESTRICT')
        batch_op.create_index(batch_op.f('ix_receipts_bill_assignment_id'), ['bill_assignment_id'], unique=False)
        batch_op.create_check_constraint('ck_receipt_billable_has_assignment',
                                         "(expense_kind = 'billable') = (bill_assignment_id IS NOT NULL)")


def downgrade() -> None:
    with op.batch_alter_table('receipts', schema=None) as batch_op:
        batch_op.drop_constraint('ck_receipt_billable_has_assignment', type_='check')
        batch_op.drop_index(batch_op.f('ix_receipts_bill_assignment_id'))
        batch_op.drop_constraint('fk_receipts_bill_assignment_id', type_='foreignkey')
        batch_op.drop_column('bill_assignment_id')
        batch_op.drop_column('expense_kind')
