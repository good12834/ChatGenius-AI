"""add agent task messages

Revision ID: 77fa75e10c66
Revises: 1583995d8149
Create Date: 2026-12-19 09:39:55.934801

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = '77fa75e10c66'
down_revision = '1583995d8149'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('agent_task_messages',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('task_id', sa.String(length=64), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('sender', sa.String(length=60), nullable=False),
    sa.Column('recipient', sa.String(length=60), nullable=False),
    sa.Column('message_type', sa.String(length=30), nullable=False),
    sa.Column('content', sa.Text(), nullable=True),
    sa.Column('payload', sa.JSON(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('agent_task_messages', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_agent_task_messages_task_id'), ['task_id'], unique=False)
        batch_op.create_index('ix_agent_task_messages_task_user', ['task_id', 'user_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_agent_task_messages_user_id'), ['user_id'], unique=False)


def downgrade():
    with op.batch_alter_table('agent_task_messages', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_task_messages_user_id'))
        batch_op.drop_index('ix_agent_task_messages_task_user')
        batch_op.drop_index(batch_op.f('ix_agent_task_messages_task_id'))

    op.drop_table('agent_task_messages')
