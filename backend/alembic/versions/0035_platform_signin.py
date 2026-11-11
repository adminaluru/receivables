"""platform admin web sign-in (P7-06a, D-26)

* platform_admins: the authenticator secret (encrypted with PLATFORM_TOTP_KEY) and the time step of
  the last code accepted, so a code is never accepted twice.
* platform_sessions: one row per signed-in browser on the platform address (only a hash of the
  cookie's token is stored).
* platform_audit: every platform sign-in, failed try, sign-out and action. The app's database login
  (APP_DB_USER) may only add and read rows: never change or delete one.
* Database functions, the ONLY way the platform pages see across companies. A platform web request
  never turns on the "every company" mode (app.system) itself: each function turns it on, runs its
  one query and sets it back before returning, and returns just counts, totals and the agreed
  fields per company. (Not with SET app.system on the function: PostgreSQL allows that only to a
  superuser, and the production migration login is not one.) The app login may run them; nobody else (REVOKE FROM PUBLIC).

      platform_company_list()        one row per company: name, slug, status, created, owner name and
                                     email, active users by role (counts), AI limit, AI spend this
                                     month (company's time zone), agents stopped
      platform_health()              one row of counts: companies, agent runs and failures in the last
                                     24 hours, jobs waiting, emails waiting and given up (7 days)
      platform_email_taken(email)    yes/no: does any account in any company have this email
      platform_slug_taken(slug)      yes/no: does a company already have this slug

  PostgreSQL only; on SQLite (no row-level security) app/platform/numbers.py runs the same queries.

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-11 18:00:00.000000
"""
import logging
import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.config import get_settings


revision: str = '0035'
down_revision: str | None = '0034'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.0035")
_ROLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Every function runs as its owner (the migration login) with a fixed search_path, so nobody can slip
# in a look-alike table. _ON turns app.system on for this transaction and _OFF sets back what it
# was, so the caller's transaction is the same after the call as before. (If the query fails, the
# transaction or savepoint is rolled back, and PostgreSQL undoes the setting with it.)
# "use_column": a bare name like status or created_at means the table's column, not the result's.
_HEADER = "LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public, pg_temp"
_BEGIN = """AS $$
#variable_conflict use_column
DECLARE
  prior text := current_setting('app.system', true);"""
_ON = "  PERFORM set_config('app.system', 'on', true);"
_OFF = "  PERFORM set_config('app.system', coalesce(prior, ''), true);"

FUNCTIONS = {
    "platform_company_list()": f"""
CREATE OR REPLACE FUNCTION platform_company_list()
RETURNS TABLE (company_id integer, name text, slug text, status text, created_at timestamptz,
               owner_name text, owner_email text, owners integer, admins integer, employees integer,
               ai_limit_cents integer, ai_spent_micros bigint, agents_stopped boolean,
               agents_stopped_count integer)
{_HEADER}
{_BEGIN}
BEGIN
{_ON}
  RETURN QUERY
    SELECT c.id, c.name::text, c.slug::text, c.status::text, c.created_at,
           (SELECT u.full_name FROM users u WHERE u.company_id = c.id AND u.role = 'owner'
             ORDER BY u.is_active DESC, u.id LIMIT 1)::text,
           (SELECT u.email FROM users u WHERE u.company_id = c.id AND u.role = 'owner'
             ORDER BY u.is_active DESC, u.id LIMIT 1)::text,
           (SELECT count(*) FROM users u WHERE u.company_id = c.id AND u.role = 'owner' AND u.is_active)::integer,
           (SELECT count(*) FROM users u WHERE u.company_id = c.id AND u.role = 'admin' AND u.is_active)::integer,
           (SELECT count(*) FROM users u WHERE u.company_id = c.id AND u.role = 'user' AND u.is_active)::integer,
           c.ai_monthly_limit_cents,
           (SELECT coalesce(sum(r.cost_micros), 0) FROM agent_runs r
             WHERE r.company_id = c.id
               AND r.started_at >= (date_trunc('month', now() AT TIME ZONE c.time_zone) AT TIME ZONE c.time_zone))::bigint,
           c.agents_stopped,
           (CASE WHEN jsonb_typeof(c.agents_stopped_list::jsonb) = 'array'
                 THEN jsonb_array_length(c.agents_stopped_list::jsonb) ELSE 0 END)::integer
      FROM companies c
     ORDER BY lower(c.name), c.id;
{_OFF}
END
$$""",
    "platform_health()": f"""
CREATE OR REPLACE FUNCTION platform_health()
RETURNS TABLE (companies_active integer, companies_suspended integer, runs_24h integer,
               runs_failed_24h integer, jobs_waiting integer, emails_waiting integer,
               emails_given_up_7d integer)
{_HEADER}
{_BEGIN}
BEGIN
{_ON}
  RETURN QUERY
    SELECT (SELECT count(*) FROM companies WHERE status = 'active')::integer,
           (SELECT count(*) FROM companies WHERE status <> 'active')::integer,
           (SELECT count(*) FROM agent_runs WHERE started_at >= now() - interval '24 hours')::integer,
           (SELECT count(*) FROM agent_runs WHERE started_at >= now() - interval '24 hours'
                                              AND status = 'failed')::integer,
           (SELECT count(*) FROM agent_jobs WHERE status = 'queued')::integer,
           (SELECT count(*) FROM email_outbox WHERE status IN ('pending', 'sending'))::integer,
           (SELECT count(*) FROM email_outbox WHERE status = 'failed'
                                                AND created_at >= now() - interval '7 days')::integer;
{_OFF}
END
$$""",
    "platform_email_taken(text)": f"""
CREATE OR REPLACE FUNCTION platform_email_taken(p_email text)
RETURNS boolean
{_HEADER}
{_BEGIN}
  found_one boolean;
BEGIN
{_ON}
  SELECT EXISTS (SELECT 1 FROM users WHERE lower(email) = lower(p_email)) INTO found_one;
{_OFF}
  RETURN found_one;
END
$$""",
    "platform_slug_taken(text)": f"""
CREATE OR REPLACE FUNCTION platform_slug_taken(p_slug text)
RETURNS boolean
{_HEADER}
{_BEGIN}
  found_one boolean;
BEGIN
{_ON}
  SELECT EXISTS (SELECT 1 FROM companies WHERE slug = lower(p_slug)) INTO found_one;
{_OFF}
  RETURN found_one;
END
$$""",
}


def _app_login() -> str | None:
    """The restricted login, on PostgreSQL only. None = nothing to grant (as in migration 0017)."""
    if op.get_bind().dialect.name != "postgresql":
        return None
    role = get_settings().app_db_user.strip()
    if not role:
        logger.warning("APP_DB_USER is not set: platform grants skipped (the app connects as the admin login).")
        return None
    if not _ROLE.fullmatch(role):
        raise ValueError(f"APP_DB_USER {role!r} is not a plain role name")
    return role


def upgrade() -> None:
    with op.batch_alter_table('platform_admins', schema=None) as batch_op:
        batch_op.add_column(sa.Column('totp_secret_encrypted', sa.Text(), nullable=False, server_default=''))
        batch_op.add_column(sa.Column('totp_last_step', sa.BigInteger(), nullable=False, server_default='0'))

    op.create_table(
        'platform_sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=False),
        sa.Column('token_version', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('last_active_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ip', sa.String(length=64), nullable=False, server_default=''),
        sa.ForeignKeyConstraint(['admin_id'], ['platform_admins.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_platform_sessions_token_hash'),
    )
    op.create_index('ix_platform_sessions_admin_id', 'platform_sessions', ['admin_id'])

    op.create_table(
        'platform_audit',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('admin_id', sa.Integer(), nullable=True),
        sa.Column('admin_email', sa.String(length=255), nullable=False, server_default=''),
        sa.Column('action', sa.String(length=40), nullable=False),
        sa.Column('detail', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=False),
        sa.Column('ip', sa.String(length=64), nullable=False, server_default=''),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_platform_audit_created_at', 'platform_audit', ['created_at'])

    if op.get_bind().dialect.name != 'postgresql':
        return
    for sql in FUNCTIONS.values():
        op.execute(sql)
    for signature in FUNCTIONS:
        op.execute(f'REVOKE ALL ON FUNCTION {signature} FROM PUBLIC')
    role = _app_login()
    if role:
        for signature in FUNCTIONS:
            op.execute(f'GRANT EXECUTE ON FUNCTION {signature} TO "{role}"')
        op.execute(f'REVOKE ALL ON platform_audit FROM "{role}"')
        op.execute(f'GRANT SELECT, INSERT ON platform_audit TO "{role}"')
        op.execute(f'GRANT USAGE ON SEQUENCE platform_audit_id_seq TO "{role}"')


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        for signature in FUNCTIONS:
            op.execute(f'DROP FUNCTION IF EXISTS {signature}')
    op.drop_index('ix_platform_audit_created_at', table_name='platform_audit')
    op.drop_table('platform_audit')
    op.drop_index('ix_platform_sessions_admin_id', table_name='platform_sessions')
    op.drop_table('platform_sessions')
    with op.batch_alter_table('platform_admins', schema=None) as batch_op:
        batch_op.drop_column('totp_last_step')
        batch_op.drop_column('totp_secret_encrypted')
