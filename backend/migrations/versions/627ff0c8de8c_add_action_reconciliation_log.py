"""add action reconciliation log

Revision ID: 627ff0c8de8c
Revises: a06f0e131de0
Create Date: 2026-12-19 12:39:12.131155

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '627ff0c8de8c'
down_revision = 'a06f0e131de0'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('agent_actions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('reconciliation_log', sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table('agent_actions', schema=None) as batch_op:
        batch_op.drop_column('reconciliation_log')
