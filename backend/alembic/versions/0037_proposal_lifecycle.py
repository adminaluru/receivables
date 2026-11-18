"""proposal lifecycle for the Deadline guard (Phase 6 Step 7, P6-02)

* agent_proposals.expires_at may be NULL: a proposal that never expires (overdue and ageing flags).
* status 'closed' (with decision_reason 'resolved'): a flag that stopped being true.
* The one-per-key rule becomes a unique index that leaves closed rows out, so a flag closed as
  resolved never blocks the same flag if its condition becomes true again. Rejected, expired and
  every other status still block it.

Downgrade: closed rows become expired (their keys get "|closed:<id>" so the old rule holds), and a
missing expiry becomes the decision time, or the proposal time + 7 days for an open one.

Revision ID: 0037
Revises: 0036
Create Date: 2026-11-18 09:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0037'
down_revision: str | None = '0036'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_STATUSES = "'proposed', 'accepted', 'edited', 'rejected', 'expired', 'failed'"
OPEN_ROWS = "status <> 'closed'"


def upgrade() -> None:
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.alter_column('expires_at', existing_type=sa.DateTime(timezone=True), nullable=True)
        batch_op.drop_constraint('ck_agent_proposal_status', type_='check')
        batch_op.create_check_constraint('ck_agent_proposal_status', f"status IN ({OLD_STATUSES}, 'closed')")
        batch_op.create_check_constraint('ck_agent_proposal_closed_reason',
                                         "status <> 'closed' OR decision_reason = 'resolved'")
        batch_op.drop_constraint('uq_agent_proposal_dedupe', type_='unique')
    op.create_index('ux_agent_proposal_dedupe_open', 'agent_proposals', ['company_id', 'dedupe_key'], unique=True,
                    postgresql_where=sa.text(OPEN_ROWS), sqlite_where=sa.text(OPEN_ROWS))


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.execute("SELECT set_config('app.system', 'on', true)")  # every company's rows (row-level security)
        week = "proposed_at + INTERVAL '7 days'"
        key = "dedupe_key || '|closed:' || id::text"
    else:
        week = "datetime(proposed_at, '+7 days')"
        key = "dedupe_key || '|closed:' || CAST(id AS TEXT)"
    op.execute(f"UPDATE agent_proposals SET dedupe_key = {key}, status = 'expired', decision_reason = '' "
               "WHERE status = 'closed'")
    op.execute("UPDATE agent_proposals SET expires_at = decided_at WHERE expires_at IS NULL AND decided_at IS NOT NULL")
    op.execute(f"UPDATE agent_proposals SET expires_at = {week} WHERE expires_at IS NULL")
    op.drop_index('ux_agent_proposal_dedupe_open', table_name='agent_proposals')
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.create_unique_constraint('uq_agent_proposal_dedupe', ['company_id', 'dedupe_key'])
        batch_op.drop_constraint('ck_agent_proposal_closed_reason', type_='check')
        batch_op.drop_constraint('ck_agent_proposal_status', type_='check')
        batch_op.create_check_constraint('ck_agent_proposal_status', f"status IN ({OLD_STATUSES})")
        batch_op.alter_column('expires_at', existing_type=sa.DateTime(timezone=True), nullable=False)
