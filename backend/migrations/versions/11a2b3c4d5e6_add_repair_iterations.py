"""add repair iterations

Revision ID: 11a2b3c4d5e6
Revises: 0d707b80ae64
Create Date: 2026-12-21 10:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '11a2b3c4d5e6'
down_revision = '0d707b80ae64'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('repair_iterations',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('plan_id', sa.Integer(), nullable=True),
    sa.Column('proposal_id', sa.String(length=40), nullable=True),
    sa.Column('iteration', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('failing_tests', sa.JSON(), nullable=True),
    sa.Column('new_failures', sa.JSON(), nullable=True),
    sa.Column('feedback', sa.Text(), nullable=True),
    sa.Column('patch_count', sa.Integer(), nullable=False),
    sa.Column('duration_ms', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['plan_id'], ['debugging_plans.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('repair_iterations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_repair_iterations_plan_id'), ['plan_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_repair_iterations_proposal_id'), ['proposal_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_repair_iterations_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_repair_iterations_user_id'), ['user_id'], unique=False)


def downgrade():
    with op.batch_alter_table('repair_iterations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_repair_iterations_user_id'))
        batch_op.drop_index(batch_op.f('ix_repair_iterations_status'))
        batch_op.drop_index(batch_op.f('ix_repair_iterations_proposal_id'))
        batch_op.drop_index(batch_op.f('ix_repair_iterations_plan_id'))

    op.drop_table('repair_iterations')
