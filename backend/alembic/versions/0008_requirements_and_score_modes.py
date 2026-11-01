"""field requirements and score modes

Revision ID: 0008_requirements
Revises: 0007_file_bytes
Create Date: 2026-11-01 12:00:00

student.ssc_score_mode / hsc_score_mode say whether the registered SSC / HSC score is a percentage (0-100) or a CGPA (0-10).
field_requirement holds the Super Admin's mandatory/optional switches for registration fields and document slots.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0008_requirements'
down_revision: Union[str, Sequence[str], None] = '0007_file_bytes'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('student', sa.Column('ssc_score_mode', sa.String(length=12), server_default='percentage', nullable=False))
    op.add_column('student', sa.Column('hsc_score_mode', sa.String(length=12), server_default='percentage', nullable=False))
    op.create_table(
        'field_requirement',
        sa.Column('key', sa.String(length=40), primary_key=True),
        sa.Column('required', sa.Boolean(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('field_requirement')
    op.drop_column('student', 'hsc_score_mode')
    op.drop_column('student', 'ssc_score_mode')
