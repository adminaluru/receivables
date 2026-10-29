"""policy versions (Phase 2 policy store)

* policy_versions: the billing rules of one scope (the company, a party or an assignment), as dated
  versions. `values` holds only the fields set at that scope (sparse); the rest is inherited.
  scope_key ("company", "party:12", "assignment:7") names the scope, so version numbers are unique
  per scope.
* Immutable: triggers make the database refuse UPDATE and DELETE (and TRUNCATE on PostgreSQL),
  like audit_log. A version is never edited; a newer one replaces it. Only scripts/seed.py --reset
  (APP_ENV=development) lifts the guard, inside its own transaction.
* The author is copied in as plain values (no foreign key), so versions outlive accounts. The
  party and assignment foreign keys are RESTRICT: policy history is never deleted with them.
* Row-level security, as in migration 0013.

Revision ID: 0019
Revises: 0018
Create Date: 2026-10-28 18:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = '0019'
down_revision: str | None = '0018'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
SCOPE_SHAPE = ("(scope = 'company' AND party_id IS NULL AND assignment_id IS NULL) OR "
               "(scope = 'party' AND party_id IS NOT NULL AND assignment_id IS NULL) OR "
               "(scope = 'assignment' AND assignment_id IS NOT NULL AND party_id IS NULL)")


def upgrade() -> None:
    op.create_table(
        'policy_versions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('scope', sa.String(length=20), nullable=False),
        sa.Column('scope_key', sa.String(length=40), nullable=False),
        sa.Column('party_id', sa.Integer(), nullable=True),
        sa.Column('assignment_id', sa.Integer(), nullable=True),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('values', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=False),
        sa.Column('reason', sa.Text(), nullable=False),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('created_by_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(SCOPE_SHAPE, name='ck_policy_scope_shape'),
        sa.CheckConstraint('version >= 1', name='ck_policy_version_positive'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['assignment_id'], ['assignments.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('company_id', 'scope_key', 'version', name='uq_policy_scope_version'),
    )
    with op.batch_alter_table('policy_versions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_policy_versions_company_id'), ['company_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_policy_versions_party_id'), ['party_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_policy_versions_assignment_id'), ['assignment_id'], unique=False)

    if op.get_bind().dialect.name == 'postgresql':
        op.execute(
            "CREATE OR REPLACE FUNCTION policy_versions_immutable() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'policy_versions is append-only'; END; $$ LANGUAGE plpgsql"
        )
        op.execute("CREATE TRIGGER policy_versions_no_change BEFORE UPDATE OR DELETE ON policy_versions "
                   "FOR EACH ROW EXECUTE FUNCTION policy_versions_immutable()")
        op.execute("CREATE TRIGGER policy_versions_no_truncate BEFORE TRUNCATE ON policy_versions "
                   "FOR EACH STATEMENT EXECUTE FUNCTION policy_versions_immutable()")
        op.execute('ALTER TABLE policy_versions ENABLE ROW LEVEL SECURITY')
        op.execute('ALTER TABLE policy_versions FORCE ROW LEVEL SECURITY')
        op.execute(f'CREATE POLICY company_isolation ON policy_versions USING ({RULE}) WITH CHECK ({RULE})')
    else:  # SQLite
        op.execute("CREATE TRIGGER policy_versions_no_update BEFORE UPDATE ON policy_versions "
                   "BEGIN SELECT RAISE(ABORT, 'policy_versions is append-only'); END")
        op.execute("CREATE TRIGGER policy_versions_no_delete BEFORE DELETE ON policy_versions "
                   "BEGIN SELECT RAISE(ABORT, 'policy_versions is append-only'); END")


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        op.execute('DROP POLICY IF EXISTS company_isolation ON policy_versions')
        op.execute('DROP TRIGGER IF EXISTS policy_versions_no_truncate ON policy_versions')
        op.execute('DROP TRIGGER IF EXISTS policy_versions_no_change ON policy_versions')
        op.execute('DROP FUNCTION IF EXISTS policy_versions_immutable()')
    with op.batch_alter_table('policy_versions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_policy_versions_assignment_id'))
        batch_op.drop_index(batch_op.f('ix_policy_versions_party_id'))
        batch_op.drop_index(batch_op.f('ix_policy_versions_company_id'))
    op.drop_table('policy_versions')
