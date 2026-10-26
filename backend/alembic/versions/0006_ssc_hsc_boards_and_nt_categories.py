"""separate SSC and HSC boards

Revision ID: 0006_boards
Revises: 0005_split_cet
Create Date: 2026-10-28 10:00:00

The single student.board becomes ssc_board and hsc_board. Existing students keep their board for both, with the
two renamed options mapped (ICSE -> "ICSE / CISCE" for the 10th and "ICSE / ISC" for the 12th, Other -> "Other
State Board"). The new NT-B, NT-C and NT-D categories are plain strings and need no schema change.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0006_boards'
down_revision: Union[str, Sequence[str], None] = '0005_split_cet'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('student', sa.Column('ssc_board', sa.String(length=32), nullable=True))
    op.add_column('student', sa.Column('hsc_board', sa.String(length=32), nullable=True))
    op.execute(
        "UPDATE student SET "
        "ssc_board = CASE board WHEN 'ICSE' THEN 'ICSE / CISCE' WHEN 'Other' THEN 'Other State Board' ELSE board END, "
        "hsc_board = CASE board WHEN 'ICSE' THEN 'ICSE / ISC' WHEN 'Other' THEN 'Other State Board' ELSE board END"
    )
    op.drop_column('student', 'board')


def downgrade() -> None:
    op.add_column('student', sa.Column('board', sa.String(length=32), nullable=True))
    op.execute(
        "UPDATE student SET board = CASE "
        "WHEN hsc_board IN ('Maharashtra State Board', 'CBSE') THEN hsc_board "
        "WHEN hsc_board LIKE 'ICSE%' THEN 'ICSE' ELSE 'Other' END"
    )
    op.drop_column('student', 'hsc_board')
    op.drop_column('student', 'ssc_board')
