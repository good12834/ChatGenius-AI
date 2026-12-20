"""add agent execution context and cancel timestamp

Revision ID: 8664edf13eeb
Revises: a019e11f8a4c
Create Date: 2026-12-19 12:12:24.781369

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '8664edf13eeb'
down_revision = 'a019e11f8a4c'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('agent_run_tasks', schema=None) as batch_op:
        batch_op.add_column(sa.Column('execution_context', sa.JSON(), nullable=True))

    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cancel_requested_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    with op.batch_alter_table('agent_runs', schema=None) as batch_op:
        batch_op.drop_column('cancel_requested_at')

    with op.batch_alter_table('agent_run_tasks', schema=None) as batch_op:
        batch_op.drop_column('execution_context')
