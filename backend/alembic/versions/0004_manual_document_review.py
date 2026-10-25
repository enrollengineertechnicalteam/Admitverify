"""manual admin review of uploaded documents

Revision ID: 0004_doc_review
Revises: 0003_blurry
Create Date: 2026-10-26 12:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0004_doc_review'
down_revision: Union[str, Sequence[str], None] = '0003_blurry'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('upload', sa.Column('admin_review_status', sa.String(length=16), server_default='PENDING', nullable=False))
    op.add_column('upload', sa.Column('rejection_reason', sa.Text(), nullable=True))
    op.add_column('upload', sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('upload', sa.Column('reviewed_by_id', sa.String(length=36), nullable=True))
    op.create_foreign_key(None, 'upload', 'app_user', ['reviewed_by_id'], ['id'])


def downgrade() -> None:
    # Dropping the column also drops its foreign key.
    for col in ('reviewed_by_id', 'reviewed_at', 'rejection_reason', 'admin_review_status'):
        op.drop_column('upload', col)
