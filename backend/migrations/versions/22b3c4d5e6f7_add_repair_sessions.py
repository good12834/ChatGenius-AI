"""add repair sessions

Revision ID: 22b3c4d5e6f7
Revises: 11a2b3c4d5e6
Create Date: 2026-12-21 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '22b3c4d5e6f7'
down_revision = '11a2b3c4d5e6'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('repair_sessions',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('plan_id', sa.Integer(), nullable=True),
    sa.Column('status', sa.String(length=30), nullable=False),
    sa.Column('error_text', sa.Text(), nullable=False),
    sa.Column('approved_scope', sa.JSON(), nullable=True),
    sa.Column('test_files', sa.JSON(), nullable=True),
    sa.Column('max_iterations', sa.Integer(), nullable=False),
    sa.Column('current_iteration', sa.Integer(), nullable=False),
    sa.Column('proposal_id', sa.String(length=40), nullable=True),
    sa.Column('cancel_requested_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('recovery_status', sa.String(length=30), nullable=True),
    sa.Column('recovered_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('result', sa.JSON(), nullable=True),
    sa.Column('error_message', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['plan_id'], ['debugging_plans.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('repair_sessions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_repair_sessions_plan_id'), ['plan_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_repair_sessions_proposal_id'), ['proposal_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_repair_sessions_status'), ['status'], unique=False)
        batch_op.create_index(batch_op.f('ix_repair_sessions_user_id'), ['user_id'], unique=False)

    with op.batch_alter_table('repair_iterations', schema=None) as batch_op:
        batch_op.add_column(sa.Column('session_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_repair_iterations_session_id'), ['session_id'], unique=False)
        batch_op.create_foreign_key('fk_repair_iterations_session_id', 'repair_sessions', ['session_id'], ['id'], ondelete='SET NULL')


def downgrade():
    with op.batch_alter_table('repair_iterations', schema=None) as batch_op:
        batch_op.drop_constraint('fk_repair_iterations_session_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_repair_iterations_session_id'))
        batch_op.drop_column('session_id')

    with op.batch_alter_table('repair_sessions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_repair_sessions_user_id'))
        batch_op.drop_index(batch_op.f('ix_repair_sessions_status'))
        batch_op.drop_index(batch_op.f('ix_repair_sessions_proposal_id'))
        batch_op.drop_index(batch_op.f('ix_repair_sessions_plan_id'))

    op.drop_table('repair_sessions')
