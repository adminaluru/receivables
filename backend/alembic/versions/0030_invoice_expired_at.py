"""when an invoice expired (Phase 3 Step 9)

* invoices.expired_at: the moment the client's submission window closed on an invoice that was
  still not submitted (the start of the day after the deadline, in the company's time zone),
  recorded the first time the expiry is seen. It stays set when the invoice is later voided or
  rebuilt, so "invoices lost to missed deadlines" can be counted. Invoices voided by a correction
  or a resubmission never get it.

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-03 18:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0030'
down_revision: str | None = '0029'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("invoices") as batch:
        batch.add_column(sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("invoices") as batch:
        batch.drop_column("expired_at")
