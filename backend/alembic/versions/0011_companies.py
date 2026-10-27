"""companies

* companies: one row per firm using the product, with minimal settings (display name, logo, primary
  colour, email sender name) and the website_inquiries_enabled flag (at most one company).
  "Kalven Technologies" (slug kalven) is created and receives the website's forms.
* company_id on every company-owned table, filled with Kalven for all existing rows, then made
  required (activity_events and email_outbox allow NULL: events before sign-in, platform emails),
  indexed, and tied to companies.
* The super admin becomes Kalven's owner. "One super admin" becomes "one owner per company".
* Employee IDs are unique per company (case-insensitive).

The audit log is append-only (triggers from 0004); they are lifted only while its rows get their
company, and put back before this migration ends.

Revision ID: 0011
Revises: 0010
Create Date: 2026-10-26 10:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0011'
down_revision: str | None = '0010'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Every company-owned table. These two allow NULL (not tied to a company): usage events before
# anyone signed in, and platform emails.
_TABLES = ['users', 'employee_profiles', 'receipts', 'line_items', 'time_entries', 'timesheet_submissions',
           'timesheet_attachments', 'advances', 'advance_repayments', 'audit_log', 'inquiries', 'reminder_log',
           'activity_events', 'email_outbox']
_NULLABLE = {'activity_events', 'email_outbox'}

_OWNER_ONLY = sa.text("role = 'owner'")
_SUPER_ONLY = sa.text("role = 'super_admin'")
_WEBSITE_INBOX = sa.text("website_inquiries_enabled")
_HAS_CODE = sa.text("employee_code <> ''")


def _is_pg() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _unprotect_audit_log() -> None:
    if _is_pg():
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_change ON audit_log")
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log")
    else:
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_delete")


def _protect_audit_log() -> None:
    """Same triggers as migration 0004 (SQLite's table rebuild drops them, so always recreate)."""
    if _is_pg():
        op.execute("CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
                   "FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()")
        op.execute("CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log "
                   "FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only()")
    else:
        op.execute("CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log "
                   "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END")
        op.execute("CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log "
                   "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END")


def upgrade() -> None:
    op.create_table(
        'companies',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('slug', sa.String(length=60), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('display_name', sa.String(length=200), nullable=False),
        sa.Column('logo_path', sa.String(length=500), nullable=False),
        sa.Column('primary_color', sa.String(length=7), nullable=False),
        sa.Column('email_sender_name', sa.String(length=200), nullable=False),
        sa.Column('website_inquiries_enabled', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_companies_slug', 'companies', ['slug'], unique=True)
    op.create_index('uq_companies_one_website_inbox', 'companies', ['website_inquiries_enabled'], unique=True,
                    postgresql_where=_WEBSITE_INBOX, sqlite_where=_WEBSITE_INBOX)

    conn = op.get_bind()
    conn.execute(sa.text(
        "INSERT INTO companies (name, slug, status, display_name, logo_path, primary_color, email_sender_name, "
        "website_inquiries_enabled, created_at) VALUES ('Kalven Technologies', 'kalven', 'active', "
        "'Kalven Technologies', '', '', 'Kalven Technologies', :yes, CURRENT_TIMESTAMP)"), {"yes": True})
    kalven = conn.execute(sa.text("SELECT id FROM companies WHERE slug = 'kalven'")).scalar_one()

    # The old global "one super admin" index goes before the users table is touched.
    op.drop_index('uq_users_single_super_admin', table_name='users')
    conn.execute(sa.text("UPDATE users SET role = 'owner' WHERE role = 'super_admin'"))

    _unprotect_audit_log()
    inspector = sa.inspect(conn)
    for table in _TABLES:
        if 'company_id' not in {c['name'] for c in inspector.get_columns(table)}:
            with op.batch_alter_table(table, schema=None) as batch_op:
                batch_op.add_column(sa.Column('company_id', sa.Integer(), nullable=True))
        conn.execute(sa.text(f"UPDATE {table} SET company_id = :kalven"), {"kalven": kalven})
        with op.batch_alter_table(table, schema=None) as batch_op:
            if table not in _NULLABLE:
                batch_op.alter_column('company_id', existing_type=sa.Integer(), nullable=False)
            batch_op.create_index(f'ix_{table}_company_id', ['company_id'], unique=False)
            batch_op.create_foreign_key(f'fk_{table}_company_id', 'companies', ['company_id'], ['id'], ondelete='RESTRICT')
    _protect_audit_log()

    op.create_index('uq_users_one_owner_per_company', 'users', ['company_id'], unique=True,
                    postgresql_where=_OWNER_ONLY, sqlite_where=_OWNER_ONLY)
    op.create_index('uq_employee_profiles_company_code', 'employee_profiles',
                    ['company_id', sa.text('lower(employee_code)')], unique=True,
                    postgresql_where=_HAS_CODE, sqlite_where=_HAS_CODE)


def downgrade() -> None:
    # Only possible while Kalven is the only company (everything folds back into one).
    op.drop_index('uq_employee_profiles_company_code', table_name='employee_profiles')
    op.drop_index('uq_users_one_owner_per_company', table_name='users')
    _unprotect_audit_log()
    for table in reversed(_TABLES):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_constraint(f'fk_{table}_company_id', type_='foreignkey')
            batch_op.drop_index(f'ix_{table}_company_id')
            batch_op.drop_column('company_id')
    _protect_audit_log()
    op.execute("UPDATE users SET role = 'super_admin' WHERE role = 'owner'")
    op.create_index('uq_users_single_super_admin', 'users', ['role'], unique=True,
                    sqlite_where=_SUPER_ONLY, postgresql_where=_SUPER_ONLY)
    op.drop_index('uq_companies_one_website_inbox', table_name='companies')
    op.drop_index('ix_companies_slug', table_name='companies')
    op.drop_table('companies')
