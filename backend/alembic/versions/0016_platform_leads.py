"""platform leads

* leads: Book a demo / Ask us anything submissions from the product landing page. Platform-level:
  no company_id (they belong to no company, and never to Kalven).
* email_outbox.reply_to: where replies to a queued email should go (the visitor, for lead emails).

Written as 0011 on the V2 UI branch, alongside Phase 1's multi-company migrations (0011-0015);
renumbered to follow them when the two branches were merged.

Revision ID: 0016
Revises: 0015
Create Date: 2026-10-23 12:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0016'
down_revision: str | None = '0015'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'leads',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('company', sa.String(length=200), nullable=False),
        sa.Column('consultants_placed', sa.Integer(), nullable=True),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('ip', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_leads_kind'), ['kind'], unique=False)
        batch_op.create_index(batch_op.f('ix_leads_ip'), ['ip'], unique=False)
        batch_op.create_index(batch_op.f('ix_leads_created_at'), ['created_at'], unique=False)
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.add_column(sa.Column('reply_to', sa.String(length=255), server_default='', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.drop_column('reply_to')
    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_leads_created_at'))
        batch_op.drop_index(batch_op.f('ix_leads_ip'))
        batch_op.drop_index(batch_op.f('ix_leads_kind'))
    op.drop_table('leads')
