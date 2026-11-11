"""audit log: who an agent acted for, and which run (Phase 6 Step 3, P6-01a, D-24 decision 2)

* audit_log.on_behalf_of_id / on_behalf_of_email: the person a delegated agent run (the Ask bar)
  acted for. Plain copies, no foreign key, like actor_id / actor_email.
* audit_log.run_id: the agent run that made the change, so one run can be followed from start to
  finish (indexed). Blank for everything people do themselves.
* Existing entries get blanks. The append-only triggers (migration 0004) are untouched: adding a
  column changes no existing row.

Revision ID: 0032
Revises: 0031
Create Date: 2026-11-10 12:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0032'
down_revision: str | None = '0031'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Plain ADD COLUMN, never a batch rebuild: rebuilding the table on SQLite would drop the
    # append-only triggers.
    op.add_column("audit_log", sa.Column("on_behalf_of_id", sa.Integer(), nullable=True))
    op.add_column("audit_log", sa.Column("on_behalf_of_email", sa.String(length=255), nullable=False,
                                         server_default=""))
    op.add_column("audit_log", sa.Column("run_id", sa.String(length=64), nullable=False, server_default=""))
    op.create_index("ix_audit_log_run_id", "audit_log", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_log_run_id", table_name="audit_log")
    op.drop_column("audit_log", "run_id")
    op.drop_column("audit_log", "on_behalf_of_email")
    op.drop_column("audit_log", "on_behalf_of_id")
