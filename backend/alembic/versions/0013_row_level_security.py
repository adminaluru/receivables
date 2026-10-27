"""row-level security

* Every company-owned table gets PostgreSQL row-level security (ENABLE + FORCE) and one policy,
  company_isolation: a row is visible and writable only when its company_id matches the
  transaction's app.company_id setting, or when app.system is "on" (system sessions and sign-in
  lookups). Both settings are set per transaction by app/tenancy.py. With neither set, no rows.
* This is the second isolation layer: it holds even if an application query forgets its company
  filter. It applies to the restricted APP_DB_USER login; superusers (the admin login used for
  migrations and scripts) bypass it.
* SQLite has no row-level security: nothing to do there.

Revision ID: 0013
Revises: 0012
Create Date: 2026-10-26 18:00:00.000000
"""
from collections.abc import Sequence

from alembic import op


revision: str = '0013'
down_revision: str | None = '0012'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The company-owned tables (models.CompanyOwned) as of this migration. A later migration that adds
# one must add the policy too — tests/test_row_level_security.py fails if a table is missing it.
TABLES = (
    'activity_events', 'advance_repayments', 'advances', 'audit_log', 'email_outbox',
    'employee_profiles', 'inquiries', 'line_items', 'receipts', 'reminder_log', 'time_entries',
    'timesheet_attachments', 'timesheet_submissions', 'users',
)

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")


def upgrade() -> None:
    if op.get_bind().dialect.name != 'postgresql':
        return
    for table in TABLES:
        op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
        op.execute(f'CREATE POLICY company_isolation ON {table} USING ({RULE}) WITH CHECK ({RULE})')


def downgrade() -> None:
    if op.get_bind().dialect.name != 'postgresql':
        return
    for table in TABLES:
        op.execute(f'DROP POLICY IF EXISTS company_isolation ON {table}')
        op.execute(f'ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE {table} DISABLE ROW LEVEL SECURITY')
