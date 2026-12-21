"""add debugging plans

Revision ID: 0d707b80ae64
Revises: b09dc02f0478
Create Date: 2026-12-20 23:05:01.992325

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '0d707b80ae64'
down_revision = 'b09dc02f0478'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('debugging_plans',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('run_id', sa.Integer(), nullable=True),
    sa.Column('conversation_id', sa.Integer(), nullable=True),
    sa.Column('error_type', sa.String(length=120), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('reproduction_status', sa.String(length=30), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('plan', sa.JSON(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['run_id'], ['agent_runs.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('debugging_plans', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_debugging_plans_conversation_id'), ['conversation_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_debugging_plans_run_id'), ['run_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_debugging_plans_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_debugging_plans_user_id'), ['user_id'], unique=False)


def downgrade():
    with op.batch_alter_table('debugging_plans', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_debugging_plans_user_id'))
        batch_op.drop_index(batch_op.f('ix_debugging_plans_status'))
        batch_op.drop_index(batch_op.f('ix_debugging_plans_run_id'))
        batch_op.drop_index(batch_op.f('ix_debugging_plans_conversation_id'))

    op.drop_table('debugging_plans')
