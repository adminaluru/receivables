"""agent proposals, per-contact message counts, email tags, autonomy levels (Phase 6 Step 4, P6-01b)

* agent_proposals: what an agent suggests; a person accepts, edits or rejects it. One row per
  agent + action + record + recipients + day (uq_agent_proposal_dedupe).
* contact_messages: one row per email sent through Hourwisely to one client contact, so the
  per-contact limits count by contact id. Filled in from the client emails already sent.
* email_outbox.category: "chasing" or "transactional" (app/email_kinds.py). Existing rows are
  tagged from their kind.
* Autonomy levels become off / propose / act. A company whose newest company-level version still
  says suggest or draft gets a NEW version with propose in their place. Past versions are never
  changed (the database refuses it anyway); old values are also read as propose.
* Row-level security on the new tables, as in migration 0013.

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-11 09:00:00.000000
"""
import json
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op


revision: str = '0033'
down_revision: str | None = '0032'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('agent_proposals', 'contact_messages')
CHASING_KINDS = ('client_po_request', 'client_approval_request', 'client_payment_reminder')
LEGACY_AUTONOMY = {'suggest': 'propose', 'draft': 'propose'}
AUTOMATIC_SENDER = 'system (approval reminders)'


def _base() -> list:
    return [sa.Column('id', sa.Integer(), nullable=False), sa.Column('company_id', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id')]


def _text(name: str, length: int | None = None) -> sa.Column:
    kind = sa.Text() if length is None else sa.String(length=length)
    return sa.Column(name, kind, nullable=False, server_default='')


def _json(name: str) -> sa.Column:
    return sa.Column(name, sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=False)


def _when(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.add_column(sa.Column('category', sa.String(length=20), nullable=False,
                                      server_default='transactional'))

    op.create_table(
        'agent_proposals', *_base(),
        sa.Column('run_id', sa.String(length=64), nullable=False),
        sa.Column('agent', sa.String(length=40), nullable=False),
        sa.Column('action', sa.String(length=30), nullable=False),
        _text('message_type', 30),
        sa.Column('target_kind', sa.String(length=40), nullable=False),
        sa.Column('target_id', sa.Integer(), nullable=False),
        sa.Column('party_id', sa.Integer(), nullable=True),
        _json('recipient_contact_ids'),
        _text('subject', 300),
        _text('body'),
        _json('facts'),
        _json('evidence'),
        sa.Column('on_behalf_of_id', sa.Integer(), nullable=True),
        sa.Column('dedupe_key', sa.String(length=300), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        _when('proposed_at', nullable=False),
        _when('expires_at', nullable=False),
        _when('decided_at'),
        sa.Column('decided_by_id', sa.Integer(), nullable=True),
        _text('decided_by_email', 255),
        _text('decision_reason'),
        _text('edited_subject', 300),
        _text('edited_body'),
        _when('applied_at'),
        sa.Column('client_email_id', sa.Integer(), nullable=True),
        sa.Column('outbox_id', sa.Integer(), nullable=True),
        _text('error'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.UniqueConstraint('company_id', 'dedupe_key', name='uq_agent_proposal_dedupe'),
        sa.CheckConstraint("status IN ('proposed', 'accepted', 'edited', 'rejected', 'expired', 'failed')",
                           name='ck_agent_proposal_status'),
        sa.CheckConstraint("action IN ('internal_flag', 'client_email', 'staff_reminder')",
                           name='ck_agent_proposal_action'),
    )
    for column in ('company_id', 'run_id', 'party_id', 'status', 'expires_at', 'outbox_id'):
        op.create_index(f'ix_agent_proposals_{column}', 'agent_proposals', [column])

    op.create_table(
        'contact_messages', *_base(),
        sa.Column('contact_id', sa.Integer(), nullable=False),
        sa.Column('party_id', sa.Integer(), nullable=False),
        sa.Column('client_email_id', sa.Integer(), nullable=True),
        sa.Column('proposal_id', sa.Integer(), nullable=True),
        sa.Column('category', sa.String(length=20), nullable=False),
        sa.Column('source', sa.String(length=20), nullable=False),
        _when('sent_at', nullable=False),
        sa.ForeignKeyConstraint(['contact_id'], ['party_contacts.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['party_id'], ['parties.id'], ondelete='RESTRICT'),
        sa.CheckConstraint("category IN ('chasing', 'transactional')", name='ck_contact_message_category'),
        sa.CheckConstraint("source IN ('person', 'automatic', 'agent')", name='ck_contact_message_source'),
    )
    op.create_index('ix_contact_messages_company_id', 'contact_messages', ['company_id'])
    op.create_index('ix_contact_messages_party_id', 'contact_messages', ['party_id'])
    op.create_index('ix_contact_messages_contact_sent', 'contact_messages', ['contact_id', 'sent_at'])

    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY company_isolation ON {table} USING ({RULE}) WITH CHECK ({RULE})')
        op.execute("SELECT set_config('app.system', 'on', true)")  # every company's rows, this transaction only

    kinds = ", ".join(f"'{k}'" for k in CHASING_KINDS)
    op.execute(f"UPDATE email_outbox SET category = 'chasing' WHERE kind IN ({kinds})")
    _count_sent_client_emails()
    _autonomy_versions()


def _load(value: object) -> object:
    return json.loads(value) if isinstance(value, str) else value  # SQLite returns the JSON text


def _count_sent_client_emails() -> None:
    """One contact_messages row per contact (To and CC) of every client email already sent."""
    bind = op.get_bind()
    contacts: dict[tuple[int, str], int] = {}
    for contact_id, party_id, email in bind.execute(sa.text(
            "SELECT id, party_id, email FROM party_contacts WHERE email IS NOT NULL")).all():
        contacts[(party_id, email.lower())] = contact_id
    rows = []
    for email_id, company_id, party_id, message_type, to, cc, sender, sent_at in bind.execute(sa.text(
            "SELECT id, company_id, party_id, message_type, to_addresses, cc_addresses, sent_by_email, sent_at "
            "FROM client_emails WHERE status = 'sent' AND sent_at IS NOT NULL ORDER BY id")).all():
        category = 'chasing' if f'client_{message_type}' in CHASING_KINDS else 'transactional'
        source = 'automatic' if sender == AUTOMATIC_SENDER else 'person'
        seen = set()
        for address in [*(_load(to) or []), *(_load(cc) or [])]:
            contact_id = contacts.get((party_id, str(address).lower()))
            if contact_id is None or contact_id in seen:
                continue
            seen.add(contact_id)
            rows.append({'company_id': company_id, 'contact_id': contact_id, 'party_id': party_id,
                         'client_email_id': email_id, 'proposal_id': None, 'category': category, 'source': source,
                         'sent_at': sent_at})
    if rows:
        op.bulk_insert(sa.table('contact_messages', *(sa.column(c) for c in rows[0])), rows)


def _autonomy_versions() -> None:
    """A new company-level version wherever the newest one still uses suggest or draft."""
    bind = op.get_bind()
    newest: dict[int, tuple] = {}
    for row in bind.execute(sa.text(
            "SELECT company_id, version, \"values\", effective_from FROM policy_versions "
            "WHERE scope_key = 'company' ORDER BY company_id, version")).all():
        newest[row[0]] = row
    today = datetime.now(timezone.utc).date()
    rows = []
    for company_id, version, values, effective_from in newest.values():
        values = dict(_load(values) or {})
        autonomy = values.get('agent_autonomy') or {}
        if not any(level in LEGACY_AUTONOMY for level in autonomy.values()):
            continue
        values['agent_autonomy'] = {k: LEGACY_AUTONOMY.get(v, v) for k, v in sorted(autonomy.items())}
        if isinstance(effective_from, str):
            effective_from = datetime.strptime(effective_from[:10], '%Y-%m-%d').date()
        rows.append({
            'company_id': company_id, 'scope': 'company', 'scope_key': 'company', 'party_id': None,
            'assignment_id': None, 'version': version + 1, 'values': values,
            'effective_from': max(today, effective_from),
            'reason': 'Agent autonomy levels are now off / propose / act: suggest and draft became propose '
                      '(Phase 6, D-24). Nothing else changed.',
            'created_by_id': None, 'created_by_email': 'system (migration 0033)',
            'created_at': datetime.now(timezone.utc),
        })
    if rows:
        table = sa.table('policy_versions', *(sa.column(c) for c in rows[0] if c != 'values'),
                         sa.column('values', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql')))
        op.bulk_insert(table, rows)


def downgrade() -> None:
    # The autonomy versions stay (versions are never deleted); old code reads propose as unknown
    # and falls back to its default.
    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'DROP POLICY IF EXISTS company_isolation ON {table}')
    for table in reversed(NEW_TABLES):
        op.drop_table(table)
    with op.batch_alter_table('email_outbox', schema=None) as batch_op:
        batch_op.drop_column('category')
