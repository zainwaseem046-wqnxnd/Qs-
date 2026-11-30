"""Stage A.3: retention release (completion milestones on contracts / commitments, retention note on applications).

Hand-written. Security layer: alembic_helpers/r0009_retention.py (frozen).

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-30
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from alembic_helpers.r0009_retention import downgrade_security, upgrade_security

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("contracts", "commitments"):
        op.add_column(table, sa.Column("practical_completion_date", sa.Date(), nullable=True))
        op.add_column(table, sa.Column("defects_end_date", sa.Date(), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_{table}_defects_after_completion"), table,
            "defects_end_date IS NULL OR practical_completion_date IS NULL "
            "OR defects_end_date >= practical_completion_date",
        )
    op.add_column("payment_applications", sa.Column("retention_note", sa.Text(), nullable=True))
    upgrade_security()


def downgrade() -> None:
    downgrade_security()
    op.drop_column("payment_applications", "retention_note")
    for table in ("contracts", "commitments"):
        op.drop_constraint(op.f(f"ck_{table}_defects_after_completion"), table, type_="check")
        op.drop_column(table, "defects_end_date")
        op.drop_column(table, "practical_completion_date")
