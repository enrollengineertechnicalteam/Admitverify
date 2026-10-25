"""registration fields and direct-upload documents

Revision ID: 0002_reg_docs
Revises: cee31fdeef09
Create Date: 2026-10-25 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0002_reg_docs'
down_revision: Union[str, Sequence[str], None] = 'cee31fdeef09'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

JSONType = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.add_column('student', sa.Column('father_name', sa.String(length=160), nullable=True))
    op.add_column('student', sa.Column('board', sa.String(length=32), nullable=True))
    op.add_column('student', sa.Column('caste_category', sa.String(length=16), nullable=True))
    op.add_column('student', sa.Column('defence_quota', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('student', sa.Column('pwd_quota', sa.Boolean(), server_default=sa.false(), nullable=False))
    for col in ('ssc_total_marks', 'hsc_total_marks', 'cet_marks', 'jee_marks'):
        op.add_column('student', sa.Column(col, sa.Float(), nullable=True))
    op.alter_column('student', 'mobile', existing_type=sa.String(length=10), nullable=True)

    op.alter_column('upload', 'document_type_id', existing_type=sa.Integer(), nullable=True)
    op.add_column('upload', sa.Column('doc_key', sa.String(length=24), nullable=True))
    op.add_column('upload', sa.Column('filename', sa.String(length=255), nullable=True))
    op.add_column('upload', sa.Column('content_type', sa.String(length=64), nullable=True))
    op.add_column('upload', sa.Column('status', sa.String(length=16), server_default='uploaded', nullable=False))
    op.add_column('upload', sa.Column('remarks', sa.Text(), nullable=True))
    op.add_column('upload', sa.Column('extracted_json', JSONType, nullable=True))
    op.add_column('upload', sa.Column('verify_json', JSONType, nullable=True))
    op.create_index(op.f('ix_upload_doc_key'), 'upload', ['doc_key'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_upload_doc_key'), table_name='upload')
    for col in ('verify_json', 'extracted_json', 'remarks', 'status', 'content_type', 'filename', 'doc_key'):
        op.drop_column('upload', col)
    op.alter_column('upload', 'document_type_id', existing_type=sa.Integer(), nullable=False)
    op.alter_column('student', 'mobile', existing_type=sa.String(length=10), nullable=False)
    for col in ('jee_marks', 'cet_marks', 'hsc_total_marks', 'ssc_total_marks', 'pwd_quota', 'defence_quota', 'caste_category', 'board', 'father_name'):
        op.drop_column('student', col)
