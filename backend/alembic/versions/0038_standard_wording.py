"""standard wording on agent proposals (Phase 6 Step 7, P6-02; owner 2026-11-18)

* agent_proposals.standard_wording: why a proposal's text is the app's fixed sentence rather than an
  AI draft: checks_failed_twice, ai_limit_reached, time_limit_reached or no_ai_provider. Empty = the AI
  wrote it. The inbox marks these "standard wording", so rules-engine text is never shown as AI writing.

Downgrade: the column is dropped.

Revision ID: 0038
Revises: 0037
Create Date: 2026-11-18 18:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0038'
down_revision: str | None = '0037'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REASONS = "'', 'checks_failed_twice', 'ai_limit_reached', 'time_limit_reached', 'no_ai_provider'"


def upgrade() -> None:
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.add_column(sa.Column('standard_wording', sa.String(length=30), nullable=False, server_default=''))
        batch_op.create_check_constraint('ck_agent_proposal_standard_wording', f"standard_wording IN ({REASONS})")


def downgrade() -> None:
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.drop_constraint('ck_agent_proposal_standard_wording', type_='check')
        batch_op.drop_column('standard_wording')
