"""demo standard wording (Phase 6 Step 7, P6-02; owner 2026-11-19)

* agent_proposals.standard_wording may also be demo_standard_wording: in the public demo the Deadline
  guard shows the app's fixed sentences only, until the Ollama run meets its targets. Its own reason,
  so it is never confused with no_ai_provider (a production warning) or counted against a model.

Downgrade: rows with the new reason become no_ai_provider, the nearest old reason (never '', which
would label a fixed sentence as AI writing), and the old check comes back.

Revision ID: 0039
Revises: 0038
Create Date: 2026-11-20 10:00:00.000000
"""
from collections.abc import Sequence

from alembic import op


revision: str = '0039'
down_revision: str | None = '0038'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "'', 'checks_failed_twice', 'ai_limit_reached', 'time_limit_reached', 'no_ai_provider'"
NEW = OLD + ", 'demo_standard_wording'"


def upgrade() -> None:
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.drop_constraint('ck_agent_proposal_standard_wording', type_='check')
        batch_op.create_check_constraint('ck_agent_proposal_standard_wording', f"standard_wording IN ({NEW})")


def downgrade() -> None:
    op.execute("UPDATE agent_proposals SET standard_wording = 'no_ai_provider' "
               "WHERE standard_wording = 'demo_standard_wording'")
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.drop_constraint('ck_agent_proposal_standard_wording', type_='check')
        batch_op.create_check_constraint('ck_agent_proposal_standard_wording', f"standard_wording IN ({OLD})")
