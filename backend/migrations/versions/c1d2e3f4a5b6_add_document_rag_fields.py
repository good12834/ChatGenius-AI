"""add document RAG fields

Revision ID: c1d2e3f4a5b6
Revises: 4a8b2c6d1f0e
Create Date: 2026-12-07 23:40:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c1d2e3f4a5b6'
down_revision = '4a8b2c6d1f0e'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'document_chunks',
        sa.Column('user_id', sa.Integer(), nullable=True),
    )
    op.add_column(
        'document_chunks',
        sa.Column('embedding', sa.JSON(), nullable=True),
    )
    op.add_column(
        'document_chunks',
        sa.Column('page_number', sa.Integer(), nullable=True),
    )

    # Existing chunks can inherit ownership from their uploaded file. They
    # keep a NULL embedding until the document is reprocessed.
    op.execute(
        "UPDATE document_chunks dc "
        "JOIN uploaded_files uf ON dc.uploaded_file_id = uf.id "
        "SET dc.user_id = uf.user_id "
        "WHERE dc.user_id IS NULL"
    )

    op.alter_column(
        'document_chunks',
        'user_id',
        existing_type=sa.Integer(),
        nullable=False,
    )
    op.create_index(
        'ix_document_chunks_user_id',
        'document_chunks',
        ['user_id'],
        unique=False,
    )
    op.create_foreign_key(
        'fk_document_chunks_user_id',
        'document_chunks',
        'users',
        ['user_id'],
        ['id'],
        ondelete='CASCADE',
    )


def downgrade():
    op.drop_constraint(
        'fk_document_chunks_user_id',
        'document_chunks',
        type_='foreignkey',
    )
    op.drop_index('ix_document_chunks_user_id', table_name='document_chunks')
    op.drop_column('document_chunks', 'page_number')
    op.drop_column('document_chunks', 'embedding')
    op.drop_column('document_chunks', 'user_id')
