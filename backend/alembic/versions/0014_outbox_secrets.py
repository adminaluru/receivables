"""outbox secrets

* email_outbox.contains_secret: the email's body holds a temporary password (an admin's new account
  or reset — those are emailed, never shown). Once such an email is sent or given up, its stored
  body is replaced (services/email_outbox.py), so the password doesn't stay in the database.

Revision ID: 0014
Revises: 0013
Create Date: 2026-10-27 10:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0014'
down_revision: str | None = '0013'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('email_outbox', sa.Column('contains_secret', sa.Boolean(), nullable=False,
                                            server_default=sa.text('false')))


def downgrade() -> None:
    with op.batch_alter_table('email_outbox') as batch:
        batch.drop_column('contains_secret')
