"""add agent task persistence and checkpoints

Revision ID: a1b2c3d4e5f6
Revises: 8a1b2c3d4e5f
Create Date: 2026-12-18 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'a1b2c3d4e5f6'
down_revision = '8a1b2c3d4e5f'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'agent_tasks',
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('conversation_id', sa.Integer(), nullable=True),
        sa.Column('loop_id', sa.String(length=64), nullable=True),
        sa.Column('kind', sa.String(length=30), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('current_plan_id', sa.String(length=64), nullable=True),
        sa.Column('step_count', sa.Integer(), nullable=False),
        sa.Column('iteration_count', sa.Integer(), nullable=False),
        sa.Column('tool_call_count', sa.Integer(), nullable=False),
        sa.Column('replan_count', sa.Integer(), nullable=False),
        sa.Column('checkpoint_count', sa.Integer(), nullable=False),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('result', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ['conversation_id'], ['conversations.id'], ondelete='CASCADE'
        ),
        sa.ForeignKeyConstraint(
            ['user_id'], ['users.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('agent_tasks', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_agent_tasks_user_id'), ['user_id'], unique=False
        )
        batch_op.create_index(
            batch_op.f('ix_agent_tasks_conversation_id'),
            ['conversation_id'],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_agent_tasks_loop_id'), ['loop_id'], unique=False
        )
        batch_op.create_index(
            batch_op.f('ix_agent_tasks_status'), ['status'], unique=False
        )

    op.create_table(
        'agent_task_checkpoints',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('task_id', sa.String(length=64), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('phase', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('step_id', sa.String(length=64), nullable=True),
        sa.Column('summary', sa.String(length=500), nullable=True),
        sa.Column('state', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ['task_id'], ['agent_tasks.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'task_id', 'sequence', name='uq_agent_checkpoint_sequence'
        ),
    )
    with op.batch_alter_table('agent_task_checkpoints', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_agent_task_checkpoints_task_id'),
            ['task_id'],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f('ix_agent_task_checkpoints_phase'),
            ['phase'],
            unique=False,
        )


def downgrade():
    with op.batch_alter_table('agent_task_checkpoints', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_task_checkpoints_phase'))
        batch_op.drop_index(batch_op.f('ix_agent_task_checkpoints_task_id'))

    op.drop_table('agent_task_checkpoints')

    with op.batch_alter_table('agent_tasks', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_tasks_status'))
        batch_op.drop_index(batch_op.f('ix_agent_tasks_loop_id'))
        batch_op.drop_index(batch_op.f('ix_agent_tasks_conversation_id'))
        batch_op.drop_index(batch_op.f('ix_agent_tasks_user_id'))

    op.drop_table('agent_tasks')
