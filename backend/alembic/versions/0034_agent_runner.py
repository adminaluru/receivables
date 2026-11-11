"""the agent runner: jobs, run log, tool traces, AI limits, emergency stop (Phase 6 Step 5, P6-01c + P6-14)

* agent_jobs: work waiting for the runner, one row per company + agent + trigger key (uq_agent_job_key),
  claimed with FOR UPDATE SKIP LOCKED so two app copies never run the same job.
* agent_runs: the run log, one summary row per run (model provider, model, prompt version, tokens,
  cost, outcome, times). Kept.
* agent_run_steps: one row per tool call of a run (the full trace). Deleted after 90 days.
* platform_settings: one row of platform-wide switches (the agents' off switch, the runner's pause
  during the demo reset), set from scripts/platform_admin.py, read on every check.
* companies: the monthly AI limit (NULL = the environment's default), the months the owner was
  emailed at 80% and 100%, the daily time for agent jobs, and the emergency stop.
* agent_proposals.read_untrusted: the run had read text a person typed.
* Row-level security on the three new company tables, as in migration 0013.

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-11 12:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision: str = '0034'
down_revision: str | None = '0033'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULE = ("company_id = NULLIF(current_setting('app.company_id', true), '')::integer "
        "OR current_setting('app.system', true) = 'on'")
NEW_TABLES = ('agent_jobs', 'agent_runs', 'agent_run_steps')


def _json(name: str) -> sa.Column:
    return sa.Column(name, sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'), nullable=False)


def _text(name: str, length: int | None = None) -> sa.Column:
    kind = sa.Text() if length is None else sa.String(length=length)
    return sa.Column(name, kind, nullable=False, server_default='')


def _int(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), nullable=False, server_default='0')


def _when(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def _base() -> list:
    return [sa.Column('id', sa.Integer(), nullable=False), sa.Column('company_id', sa.Integer(), nullable=False),
            sa.ForeignKeyConstraint(['company_id'], ['companies.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id')]


def upgrade() -> None:
    with op.batch_alter_table('companies', schema=None) as batch_op:
        batch_op.add_column(sa.Column('ai_monthly_limit_cents', sa.Integer(), nullable=True))
        batch_op.add_column(_text('ai_alert_80_month', 7))
        batch_op.add_column(_text('ai_alert_100_month', 7))
        batch_op.add_column(sa.Column('agents_daily_time', sa.String(length=5), nullable=False,
                                      server_default='06:00'))
        batch_op.add_column(sa.Column('agents_stopped', sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column('agents_stopped_list', sa.JSON().with_variant(postgresql.JSONB(), 'postgresql'),
                                      nullable=True))
    op.execute("UPDATE companies SET agents_stopped_list = '[]' WHERE agents_stopped_list IS NULL")

    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.add_column(sa.Column('read_untrusted', sa.Boolean(), nullable=False, server_default=sa.false()))

    op.create_table(
        'platform_settings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('agents_off', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('runner_paused', sa.Boolean(), nullable=False, server_default=sa.false()),
        _when('updated_at', nullable=False),
        _text('updated_by', 255),
        sa.PrimaryKeyConstraint('id'),
    )
    op.execute("INSERT INTO platform_settings (id, agents_off, runner_paused, updated_at, updated_by) "
               "VALUES (1, false, false, CURRENT_TIMESTAMP, 'migration 0034')")

    op.create_table(
        'agent_jobs', *_base(),
        sa.Column('agent', sa.String(length=40), nullable=False),
        sa.Column('trigger', sa.String(length=20), nullable=False),
        sa.Column('key', sa.String(length=200), nullable=False),
        _json('payload'),
        sa.Column('status', sa.String(length=20), nullable=False),
        _when('run_after', nullable=False),
        _int('attempts'),
        _when('claimed_at'),
        _when('finished_at'),
        _text('last_error'),
        _text('note', 200),
        _when('created_at', nullable=False),
        sa.UniqueConstraint('company_id', 'agent', 'key', name='uq_agent_job_key'),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'failed', 'skipped')", name='ck_agent_job_status'),
    )
    op.create_index('ix_agent_jobs_company_id', 'agent_jobs', ['company_id'])
    op.create_index('ix_agent_jobs_due', 'agent_jobs', ['status', 'run_after'])

    op.create_table(
        'agent_runs', *_base(),
        sa.Column('run_id', sa.String(length=64), nullable=False),
        sa.Column('job_id', sa.Integer(), nullable=True),
        sa.Column('agent', sa.String(length=40), nullable=False),
        _text('agent_version', 20),
        _text('trigger', 20),
        sa.Column('on_behalf_of_id', sa.Integer(), nullable=True),
        _text('provider', 40),
        _text('model', 120),
        _text('prompt_version', 40),
        sa.Column('status', sa.String(length=20), nullable=False),
        _text('error'),
        _when('started_at', nullable=False),
        _when('finished_at'),
        _int('model_calls'), _int('tokens_in'), _int('tokens_out'), _int('cost_micros'), _int('tool_calls'),
        _json('proposal_ids'),
        sa.Column('read_untrusted', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint('run_id', name='uq_agent_runs_run_id'),
        sa.CheckConstraint("status IN ('running', 'done', 'failed', 'stopped', 'over_budget')",
                           name='ck_agent_run_status'),
    )
    op.create_index('ix_agent_runs_company_id', 'agent_runs', ['company_id'])
    op.create_index('ix_agent_runs_job_id', 'agent_runs', ['job_id'])
    op.create_index('ix_agent_runs_company_started', 'agent_runs', ['company_id', 'started_at'])

    op.create_table(
        'agent_run_steps', *_base(),
        sa.Column('run_id', sa.String(length=64), nullable=False),
        sa.Column('step', sa.Integer(), nullable=False),
        sa.Column('tool', sa.String(length=60), nullable=False),
        _json('input'),
        sa.Column('outcome', sa.String(length=20), nullable=False),
        _text('error'),
        _int('duration_ms'),
        _when('created_at', nullable=False),
        sa.CheckConstraint("outcome IN ('ok', 'refused', 'error')", name='ck_agent_run_step_outcome'),
    )
    op.create_index('ix_agent_run_steps_company_id', 'agent_run_steps', ['company_id'])
    op.create_index('ix_agent_run_steps_run_id', 'agent_run_steps', ['run_id'])
    op.create_index('ix_agent_run_steps_company_created', 'agent_run_steps', ['company_id', 'created_at'])

    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
            op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
            op.execute(f'CREATE POLICY company_isolation ON {table} USING ({RULE}) WITH CHECK ({RULE})')


def downgrade() -> None:
    if op.get_bind().dialect.name == 'postgresql':
        for table in NEW_TABLES:
            op.execute(f'DROP POLICY IF EXISTS company_isolation ON {table}')
    for table in reversed(NEW_TABLES):
        op.drop_table(table)
    op.drop_table('platform_settings')
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.drop_column('read_untrusted')
    with op.batch_alter_table('companies', schema=None) as batch_op:
        for column in ('agents_stopped_list', 'agents_stopped', 'agents_daily_time', 'ai_alert_100_month',
                       'ai_alert_80_month', 'ai_monthly_limit_cents'):
            batch_op.drop_column(column)
