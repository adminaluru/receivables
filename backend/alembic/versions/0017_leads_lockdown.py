"""leads lockdown

* lead_rate_limits: one row per landing-page form submission, for the per-network hourly limit. It
  holds a keyed hash of the visitor's IP (HMAC-SHA256, services/leads.py), never the IP itself, and
  rows older than 24 hours are deleted as new submissions arrive.
* leads.ip is dropped: the raw IP is no longer stored with a lead (existing values are discarded).
* PostgreSQL grants for the restricted app login (APP_DB_USER): INSERT only on leads — the app can
  add a lead but never read, change or delete one (that is done with the admin login, e.g. the
  retention cleanup) — and SELECT/INSERT/DELETE on lead_rate_limits. Skipped, with a warning, when
  APP_DB_USER is not set.

Revision ID: 0017
Revises: 0016
Create Date: 2026-10-27 18:00:00.000000
"""
import logging
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.config import get_settings


revision: str = '0017'
down_revision: str | None = '0016'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.0017")
_ROLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _app_login() -> str | None:
    """The restricted login to grant to, on PostgreSQL only. None = nothing to grant."""
    if op.get_bind().dialect.name != "postgresql":
        return None
    role = get_settings().app_db_user.strip()
    if not role:
        logger.warning("APP_DB_USER is not set: leads grants skipped (the app connects as the admin login).")
        return None
    if not _ROLE.fullmatch(role):
        raise ValueError(f"APP_DB_USER {role!r} is not a plain role name")
    return role


def upgrade() -> None:
    op.create_table(
        'lead_rate_limits',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('ip_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('lead_rate_limits', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_lead_rate_limits_ip_hash'), ['ip_hash'], unique=False)
        batch_op.create_index(batch_op.f('ix_lead_rate_limits_created_at'), ['created_at'], unique=False)
    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_leads_ip'))
        batch_op.drop_column('ip')

    role = _app_login()
    if role:
        op.execute(f'REVOKE ALL ON leads FROM "{role}"')
        op.execute(f'GRANT INSERT ON leads TO "{role}"')
        op.execute(f'GRANT USAGE ON SEQUENCE leads_id_seq TO "{role}"')
        op.execute(f'REVOKE ALL ON lead_rate_limits FROM "{role}"')
        op.execute(f'GRANT SELECT, INSERT, DELETE ON lead_rate_limits TO "{role}"')
        op.execute(f'GRANT USAGE ON SEQUENCE lead_rate_limits_id_seq TO "{role}"')


def downgrade() -> None:
    role = _app_login()
    if role:
        op.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON leads TO "{role}"')
    with op.batch_alter_table('leads', schema=None) as batch_op:
        batch_op.add_column(sa.Column('ip', sa.String(length=64), server_default='', nullable=False))
        batch_op.create_index(batch_op.f('ix_leads_ip'), ['ip'], unique=False)
    with op.batch_alter_table('lead_rate_limits', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_lead_rate_limits_created_at'))
        batch_op.drop_index(batch_op.f('ix_lead_rate_limits_ip_hash'))
    op.drop_table('lead_rate_limits')
