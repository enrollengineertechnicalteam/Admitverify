"""CET and JEE become separate checklist documents

Revision ID: 0005_split_cet
Revises: 0004_doc_review
Create Date: 2026-10-27 10:00:00

Documents uploaded under the old combined "cet_jee" slot move to "mht_cet". Category codes (VJ, NT) are plain
strings and need no schema change.
"""
from typing import Sequence, Union

from alembic import op

revision: str = '0005_split_cet'
down_revision: Union[str, Sequence[str], None] = '0004_doc_review'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE upload SET doc_key = 'mht_cet' WHERE doc_key = 'cet_jee'")


def downgrade() -> None:
    op.execute("UPDATE upload SET doc_key = 'cet_jee' WHERE doc_key IN ('mht_cet', 'jee')")
