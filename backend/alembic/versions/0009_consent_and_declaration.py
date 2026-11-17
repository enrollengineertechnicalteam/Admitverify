"""student consent, share gate and counsellor declaration

Revision ID: 0009_consent
Revises: 0008_requirements
Create Date: 2026-11-02 12:00:00

upload.shared_with_admin hides a student's draft uploads from admins until they share them; uploads that already
exist are backfilled as shared. student.consent_accepted_at and student.counsellor_declaration_at record the two declarations.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0009_consent'
down_revision: Union[str, Sequence[str], None] = '0008_requirements'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("upload", sa.Column("shared_with_admin", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE upload SET shared_with_admin = TRUE")
    op.add_column("student", sa.Column("consent_accepted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("student", sa.Column("counsellor_declaration_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("student", "counsellor_declaration_at")
    op.drop_column("student", "consent_accepted_at")
    op.drop_column("upload", "shared_with_admin")
