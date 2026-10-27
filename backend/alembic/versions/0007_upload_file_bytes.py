"""keep the uploaded file in the database

Revision ID: 0007_file_bytes
Revises: 0006_boards
Create Date: 2026-10-28 18:00:00

Free container hosts have an ephemeral disk. The bytes are stored on the upload row too, and the file is written back
to disk when it is missing. Existing rows are filled in by `python -m app.seed` (from the files that are still on disk).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0007_file_bytes'
down_revision: Union[str, Sequence[str], None] = '0006_boards'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('upload', sa.Column('file_bytes', sa.LargeBinary(), nullable=True))


def downgrade() -> None:
    op.drop_column('upload', 'file_bytes')
