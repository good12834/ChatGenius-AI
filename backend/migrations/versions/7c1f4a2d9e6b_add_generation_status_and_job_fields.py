"""add generation status and job lifecycle fields

Revision ID: 7c1f4a2d9e6b
Revises: e9db378aaa1d
Create Date: 2026-12-07 20:15:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '7c1f4a2d9e6b'
down_revision = 'e9db378aaa1d'
branch_labels = None
depends_on = None


def upgrade():
    # Align the generation job table with the Phase 7.3 lifecycle:
    # model_name / started_at / finished_at.
    with op.batch_alter_table('generation_jobs', schema=None) as batch_op:
        batch_op.alter_column(
            'model_key',
            new_column_name='model_name',
            existing_type=sa.String(length=150),
            existing_nullable=False,
        )
        batch_op.alter_column(
            'created_at',
            new_column_name='started_at',
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
        )
        batch_op.alter_column(
            'updated_at',
            new_column_name='finished_at',
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=True,
            nullable=True,
        )

    with op.batch_alter_table('generation_jobs', schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f('ix_generation_jobs_status'),
            ['status'],
            unique=False,
        )

    # Existing messages are complete answers; new partial answers will be
    # written with "interrupted".
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.add_column(sa.Column(
            'generation_status',
            sa.String(length=20),
            server_default='completed',
            nullable=False,
        ))


def downgrade():
    with op.batch_alter_table('messages', schema=None) as batch_op:
        batch_op.drop_column('generation_status')

    # finished_at is nullable while a job is running; updated_at was not.
    op.execute(
        "UPDATE generation_jobs "
        "SET finished_at = CURRENT_TIMESTAMP "
        "WHERE finished_at IS NULL"
    )

    with op.batch_alter_table('generation_jobs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_generation_jobs_status'))

    with op.batch_alter_table('generation_jobs', schema=None) as batch_op:
        batch_op.alter_column(
            'finished_at',
            new_column_name='updated_at',
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=True,
            nullable=False,
        )
        batch_op.alter_column(
            'started_at',
            new_column_name='created_at',
            existing_type=sa.DateTime(timezone=True),
            existing_nullable=False,
        )
        batch_op.alter_column(
            'model_name',
            new_column_name='model_key',
            existing_type=sa.String(length=150),
            existing_nullable=False,
        )
