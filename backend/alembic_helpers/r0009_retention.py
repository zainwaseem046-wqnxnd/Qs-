"""Security layer for revision 0009 (frozen): the retention note is part of the frozen claim."""

from __future__ import annotations

from alembic import op
from alembic_helpers.r0008_incoming_payments import CONTENT as CONTENT_0008
from alembic_helpers.r0008_incoming_payments import guard_sql

CONTENT = [*CONTENT_0008, "retention_note"]


def upgrade_security() -> None:
    op.execute(guard_sql(CONTENT))


def downgrade_security() -> None:
    op.execute(guard_sql(CONTENT_0008))
