"""employee profiles

* employee_profiles: one row per user with their role and responsibilities and the client they
  work for (maintained by admins), plus their own contact details.

Revision ID: 0006
Revises: 0005
Create Date: 2026-10-13 14:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = '0006'
down_revision: str | None = '0005'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('employee_profiles',
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('phone', sa.String(length=50), nullable=False),
    sa.Column('address', sa.Text(), nullable=False),
    sa.Column('emergency_contact_name', sa.String(length=200), nullable=False),
    sa.Column('emergency_contact_phone', sa.String(length=50), nullable=False),
    sa.Column('employee_code', sa.String(length=50), nullable=False),
    sa.Column('job_title', sa.String(length=200), nullable=False),
    sa.Column('department', sa.String(length=200), nullable=False),
    sa.Column('employment_type', sa.String(length=50), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=True),
    sa.Column('work_location', sa.String(length=200), nullable=False),
    sa.Column('reports_to', sa.String(length=200), nullable=False),
    sa.Column('responsibilities', sa.Text(), nullable=False),
    sa.Column('client_name', sa.String(length=200), nullable=False),
    sa.Column('client_project', sa.String(length=200), nullable=False),
    sa.Column('client_address', sa.Text(), nullable=False),
    sa.Column('client_manager_name', sa.String(length=200), nullable=False),
    sa.Column('client_manager_email', sa.String(length=255), nullable=False),
    sa.Column('client_manager_phone', sa.String(length=50), nullable=False),
    sa.Column('assignment_start', sa.Date(), nullable=True),
    sa.Column('assignment_end', sa.Date(), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('user_id')
    )


def downgrade() -> None:
    op.drop_table('employee_profiles')
