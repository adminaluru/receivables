"""client contacts, default recipients and client emails (Phase 3 Step 3, P3-16)

* party_contacts: people at a party (name, email, role, phone) with "can approve" and "escalation
  contact" flags. Email is unique per party and stored in lower case. A contact with no email is
  never active.
* party_recipient_defaults: the To and CC contacts of each message type, per party.
* company_internal_bcc: staff copied in BCC on client-facing email (company accounts only).
* client_emails: client-facing drafts and sent mail; client_email_actions: what the client did
  (link clicked, reply recorded, evidence uploaded), recorded from Step 5.
* email_outbox.cc_addresses / bcc_addresses.
* assignments.project_name (optional) and companies.profile_clients_converted_at (the one-time
  profile helper, services/profile_clients.py).
* Row-level security on the new tables, as in migration 0013. Foreign keys are RESTRICT.
* Data: the retired policy field authorised_approvers becomes contacts. For each party, every value
  in any of its policy versions (the versions themselves are never changed): an email becomes an
  active contact that can approve (named after the address, for an admin to rename); a name or role
  with no email becomes an inactive one that can approve, which the client page flags as "needs an
  email". Duplicates (ignoring case) are added once.

Revision ID: 0023
Revises: 0022
Create Date: 2026-10-29 22:00:00.000000
"""
import json
import re
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB


revision: str = '0023'
down_revision: str | None = '0022'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('party_contacts', 'party_recipient_defaults', 'company_internal_bcc', 'client_emails',
              'client_email_actions')
MESSAGE_TYPES = "message_type IN ('po_request', 'approval_request', 'invoice_submission', 'payment_reminder')"
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _json(name: str) -> sa.Column:
    return sa.Column(name, sa.JSON().with_variant(JSONB(), 'postgresql'), nullable=False)


def _company_and_id() -> list[sa.Column]:
    return [sa.Column('id', sa.Integer(), nullable=False), sa.Column('company_id', sa.Integer(), nullable=False)]


def _index(table: str, *columns: str) -> None:
    with op.batch_alter_table(table, schema=None) as batch_op:
        for column in columns:
            batch_op.create_index(batch_op.f(f'ix_{table}_{column}'), [column], unique=False)


def upgrade() -> None:
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('project_name', sa.String(length=200), server_default='', nullable=False))
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.add_column(sa.Column('profile_clients_converted_at', sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cc_addresses', sa.Text(), server_default='', nullable=False))
        batch_op.add_column(sa.Column('bcc_addresses', sa.Text(), server_default='', nullable=False))

    op.create_table(
        'party_contacts', *_company_and_id(),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=True),
        sa.Column('role', sa.String(length=100), nullable=False),
        sa.Column('phone', sa.String(length=50), nullable=False),
        sa.Column('can_approve', sa.Boolean(), nullable=False),
        sa.Column('is_escalation', sa.Boolean(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint('email IS NOT NULL OR NOT active', name='ck_party_contact_active_has_email'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('party_id', 'email', name='uq_party_contact_email'),
    )
    _index('party_contacts', 'company_id', 'party_id')

    op.create_table(
        'party_recipient_defaults', *_company_and_id(),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('message_type', sa.String(length=30), nullable=False),
        sa.Column('contact_id', sa.Integer(), nullable=False),
        sa.Column('slot', sa.String(length=5), nullable=False),
        sa.CheckConstraint(MESSAGE_TYPES, name='ck_recipient_default_message_type'),
        sa.CheckConstraint("slot IN ('to', 'cc')", name='ck_recipient_default_slot'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['contact_id'], ['party_contacts.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('party_id', 'message_type', 'contact_id', name='uq_recipient_default'),
    )
    _index('party_recipient_defaults', 'company_id', 'party_id', 'contact_id')

    op.create_table(
        'company_internal_bcc', *_company_and_id(),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id', name='uq_internal_bcc_user'),
    )
    _index('company_internal_bcc', 'company_id', 'user_id')

    op.create_table(
        'client_emails', *_company_and_id(),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('message_type', sa.String(length=30), nullable=False),
        _json('to_addresses'), _json('cc_addresses'), _json('bcc_addresses'),
        sa.Column('subject', sa.String(length=300), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('related_kind', sa.String(length=30), nullable=False),
        sa.Column('related_id', sa.Integer(), nullable=True),
        sa.Column('outbox_id', sa.Integer(), nullable=True),
        sa.Column('created_by_email', sa.String(length=255), nullable=False),
        sa.Column('sent_by_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(MESSAGE_TYPES, name='ck_client_email_message_type'),
        sa.CheckConstraint("status IN ('draft', 'sent')", name='ck_client_email_status'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    _index('client_emails', 'company_id', 'party_id', 'status')

    op.create_table(
        'client_email_actions', *_company_and_id(),
        sa.Column('client_email_id', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(length=30), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('actor_email', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("action IN ('link_clicked', 'reply_recorded', 'evidence_uploaded')",
                           name='ck_client_email_action'),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['client_email_id'], ['client_emails.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    _index('client_email_actions', 'company_id', 'client_email_id')

    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY company_isolation ON {table} USING ({RULE}) WITH CHECK ({RULE})')

    _approvers_to_contacts()


def _approvers_to_contacts() -> None:
    """authorised_approvers (any version of a party's policy) → contacts that can approve."""
    bind = op.get_bind()
    if bind.dialect.name == 'postgresql':
        op.execute("SELECT set_config('app.system', 'on', true)")  # every company's rows, this transaction only
    rows = bind.execute(sa.text(
        "SELECT company_id, party_id, \"values\" FROM policy_versions WHERE scope = 'party' ORDER BY id")).all()
    now = datetime.now(timezone.utc)
    seen: set[tuple[int, str]] = set()
    contacts = []
    for company_id, party_id, values in rows:
        if isinstance(values, str):  # SQLite returns the JSON text
            values = json.loads(values)
        for item in (values or {}).get('authorised_approvers') or []:
            text = str(item).strip()
            if not text or (party_id, text.lower()) in seen:
                continue
            seen.add((party_id, text.lower()))
            is_email = bool(_EMAIL.fullmatch(text))
            contacts.append({
                'company_id': company_id, 'party_id': party_id, 'name': text[:200],
                'email': text.lower() if is_email else None, 'role': 'Approver', 'phone': '',
                'can_approve': True, 'is_escalation': False, 'active': is_email,
                'created_at': now, 'updated_at': now,
            })
    if contacts:
        table = sa.table('party_contacts', *(sa.column(c) for c in contacts[0]))
        op.bulk_insert(table, contacts)


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'DROP POLICY IF EXISTS company_isolation ON {table}')
    for table in reversed(NEW_TABLES):
        op.drop_table(table)
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.drop_column('bcc_addresses')
        batch_op.drop_column('cc_addresses')
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.drop_column('profile_clients_converted_at')
    with op.batch_alter_table('assignments', schema=None) as batch_op:
        batch_op.drop_column('project_name')
