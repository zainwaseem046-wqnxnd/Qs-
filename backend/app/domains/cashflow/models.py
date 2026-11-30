"""Cash-flow plan: the user's planned cash in / out for future months. It is a plan, so it stays editable; actual
and scheduled cash come from recorded payments and certificates and are never stored here."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Timestamps, UUIDPrimaryKey


class CashFlowPlanLine(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "cash_flow_plan_lines"
    __table_args__ = (
        UniqueConstraint("project_id", "month"),
        CheckConstraint("EXTRACT(DAY FROM month) = 1", name="first_of_month"),
        CheckConstraint("planned_in >= 0 AND planned_out >= 0", name="non_negative"),
    )

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    month: Mapped[date] = mapped_column(Date, nullable=False)
    planned_in: Mapped[Decimal] = mapped_column(Numeric(19, 2), nullable=False, default=0, server_default="0")
    planned_out: Mapped[Decimal] = mapped_column(Numeric(19, 2), nullable=False, default=0, server_default="0")
    note: Mapped[str | None] = mapped_column(String(300))
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
