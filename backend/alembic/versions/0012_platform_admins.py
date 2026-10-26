"""platform admins

* platform_admins: the people who run the platform (create companies and their owners). Not tied
  to any company and never in the users table. Managed with scripts/platform_admin.py; no web
  sign-in yet.

Revision ID: 0012
Revises: 0011
Create Date: 2026-10-26 10:30:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0012'
down_revision: str | None = '0011'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'platform_admins',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('full_name', sa.String(length=255), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False),
        sa.Column('token_version', sa.Integer(), server_default='0', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_platform_admins_email', 'platform_admins', ['email'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_platform_admins_email', table_name='platform_admins')
    op.drop_table('platform_admins')
