"""a promised payment date on a reply to a payment reminder (Phase 3 Step 8)

* client_email_actions.promised_on: the day the client said they would pay, recorded with their
  reply. Once it has passed without a payment, the next reminder copies in the escalation contact.

Revision ID: 0029
Revises: 0028
Create Date: 2026-11-03 16:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0029'
down_revision: str | None = '0028'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("client_email_actions") as batch:
        batch.add_column(sa.Column("promised_on", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("client_email_actions") as batch:
        batch.drop_column("promised_on")
