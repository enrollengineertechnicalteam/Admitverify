"""flag very blurry uploads instead of rejecting them

Revision ID: 0003_blurry
Revises: 0002_reg_docs
Create Date: 2026-10-26 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0003_blurry'
down_revision: Union[str, Sequence[str], None] = '0002_reg_docs'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('upload', sa.Column('is_blurry', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    op.drop_column('upload', 'is_blurry')
