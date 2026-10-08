"""roles (super admin) and audit log

* users.temp_password_expires_at: system-generated temporary passwords expire.
* uq_users_single_super_admin: a unique index over only role='super_admin' rows, so the database
  itself allows at most one super admin. (Promotion of the configured account happens at startup.)
* audit_log: append-only record of privileged account actions. No foreign keys (entries outlive
  accounts). Triggers make the database refuse UPDATE and DELETE (and TRUNCATE on PostgreSQL).
* Privileged events that used to be written to the usage log (activity_events: user_created,
  password_reset) are moved into audit_log. Before this version admins could act only on regular
  users, so every moved entry targets a user and stays visible to admins.

Revision ID: 0004
Revises: 0003
"""
import json
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SUPER_ONLY = sa.text("role = 'super_admin'")
_MOVED_EVENTS = {"user_created": "created", "password_reset": "temporary_password_issued"}


def _protect_audit_log() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(
            "CREATE OR REPLACE FUNCTION audit_log_append_only() RETURNS trigger AS $$ "
            "BEGIN RAISE EXCEPTION 'audit_log is append-only'; END; $$ LANGUAGE plpgsql"
        )
        op.execute("CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE ON audit_log "
                   "FOR EACH ROW EXECUTE FUNCTION audit_log_append_only()")
        op.execute("CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log "
                   "FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only()")
    else:  # SQLite
        op.execute("CREATE TRIGGER audit_log_no_update BEFORE UPDATE ON audit_log "
                   "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END")
        op.execute("CREATE TRIGGER audit_log_no_delete BEFORE DELETE ON audit_log "
                   "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END")


def _move_account_events_from_activity() -> None:
    conn = op.get_bind()
    emails = dict(conn.execute(sa.text("SELECT id, email FROM users")).all())
    rows = conn.execute(sa.text(
        "SELECT id, user_id, event, detail, created_at FROM activity_events "
        "WHERE event IN ('user_created', 'password_reset') ORDER BY id"
    )).all()
    audit = sa.table(
        "audit_log", sa.column("created_at"), sa.column("actor_id"), sa.column("actor_email"),
        sa.column("action"), sa.column("target_id"), sa.column("target_email"), sa.column("target_role"),
        sa.column("changes"),
    )
    for ev_id, actor_id, event, detail, created_at in rows:
        try:
            target_id = json.loads(detail or "{}").get("target_user_id")
        except ValueError:
            target_id = None
        conn.execute(audit.insert().values(
            created_at=created_at, actor_id=actor_id, actor_email=emails.get(actor_id, ""),
            action=_MOVED_EVENTS[event], target_id=target_id, target_email=emails.get(target_id, ""),
            target_role="user",  # admins could only manage regular users before this version
            changes=json.dumps({"migrated_from": "activity_log", "activity_event_id": ev_id}),
        ))
    conn.execute(sa.text("DELETE FROM activity_events WHERE event IN ('user_created', 'password_reset')"))


def upgrade() -> None:
    op.create_table('audit_log',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('actor_id', sa.Integer(), nullable=True),
        sa.Column('actor_email', sa.String(length=255), nullable=False),
        sa.Column('action', sa.String(length=50), nullable=False),
        sa.Column('target_id', sa.Integer(), nullable=True),
        sa.Column('target_email', sa.String(length=255), nullable=False),
        sa.Column('target_role', sa.String(length=20), nullable=False),
        sa.Column('changes', sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_audit_log_action'), ['action'], unique=False)
        batch_op.create_index(batch_op.f('ix_audit_log_created_at'), ['created_at'], unique=False)
        batch_op.create_index(batch_op.f('ix_audit_log_target_role'), ['target_role'], unique=False)

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('temp_password_expires_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('uq_users_single_super_admin', 'users', ['role'], unique=True,
                    sqlite_where=_SUPER_ONLY, postgresql_where=_SUPER_ONLY)

    _move_account_events_from_activity()
    _protect_audit_log()


def downgrade() -> None:
    # The audit trail is dropped with its table; super admins go back to plain admins.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_change ON audit_log")
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log")
        op.execute("DROP FUNCTION IF EXISTS audit_log_append_only()")
    else:
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_update")
        op.execute("DROP TRIGGER IF EXISTS audit_log_no_delete")
    op.drop_index('uq_users_single_super_admin', table_name='users')
    op.execute("UPDATE users SET role = 'admin' WHERE role = 'super_admin'")
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('temp_password_expires_at')
    with op.batch_alter_table('audit_log', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_audit_log_target_role'))
        batch_op.drop_index(batch_op.f('ix_audit_log_created_at'))
        batch_op.drop_index(batch_op.f('ix_audit_log_action'))
    op.drop_table('audit_log')
