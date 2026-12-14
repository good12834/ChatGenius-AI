"""add secure upload metadata

Revision ID: 4a8b2c6d1f0e
Revises: 7c1f4a2d9e6b
Create Date: 2026-12-07 22:55:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '4a8b2c6d1f0e'
down_revision = '7c1f4a2d9e6b'
branch_labels = None
depends_on = None


def upgrade():
    # ``file_extension`` is new in Phase 7.4. Backfill existing rows from
    # their original filenames before requiring the column.
    op.add_column(
        'uploaded_files',
        sa.Column('file_extension', sa.String(length=10), nullable=True),
    )
    op.execute(
        "UPDATE uploaded_files "
        "SET file_extension = LOWER("
        "CASE WHEN original_filename LIKE '%.%' "
        "THEN CONCAT('.', SUBSTRING_INDEX(original_filename, '.', -1)) "
        "ELSE '.bin' END) "
        "WHERE file_extension IS NULL"
    )
    op.alter_column(
        'uploaded_files',
        'file_extension',
        existing_type=sa.String(length=10),
        nullable=False,
    )

    # UUID-based stored filenames must never collide.
    op.create_index(
        'uq_uploaded_files_stored_filename',
        'uploaded_files',
        ['stored_filename'],
        unique=True,
    )


def downgrade():
    op.drop_index('uq_uploaded_files_stored_filename', table_name='uploaded_files')
    op.drop_column('uploaded_files', 'file_extension')
