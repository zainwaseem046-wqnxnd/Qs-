"""Stage A.2: incoming (subcontractor / supplier) payment applications.

Hand-written (small, reviewable). Downgrade deletes incoming applications (destructive by nature). Security layer: alembic_helpers/r0008_incoming_payments.py (frozen).

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-30
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op
from alembic_helpers.r0008_incoming_payments import downgrade_security, upgrade_security

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("payment_applications", sa.Column("commitment_id", sa.UUID(), nullable=True))
    op.create_foreign_key(op.f("fk_payment_applications_commitment_id_commitments"), "payment_applications",
                          "commitments", ["commitment_id"], ["id"], ondelete="RESTRICT")
    op.create_index(op.f("ix_payment_applications_commitment_id"), "payment_applications", ["commitment_id"])
    op.alter_column("payment_applications", "contract_id", existing_type=sa.UUID(), nullable=True)
    op.create_check_constraint(op.f("ck_payment_applications_one_target"), "payment_applications",
                               "(contract_id IS NULL) <> (commitment_id IS NULL)")
    op.create_unique_constraint(op.f("uq_payment_applications_commitment_id_number"), "payment_applications",
                                ["commitment_id", "number"])

    op.add_column("payment_application_lines", sa.Column("commitment_line_id", sa.UUID(), nullable=True))
    op.create_foreign_key(op.f("fk_payment_application_lines_commitment_line_id_commitment_lines"),
                          "payment_application_lines", "commitment_lines", ["commitment_line_id"], ["id"],
                          ondelete="RESTRICT")
    op.drop_constraint(op.f("ck_payment_application_lines_one_source"), "payment_application_lines", type_="check")
    op.create_check_constraint(op.f("ck_payment_application_lines_one_source"), "payment_application_lines",
                               "num_nonnulls(contract_line_id, change_order_id, commitment_line_id) = 1")
    op.create_unique_constraint(op.f("uq_payment_application_lines_application_id_commitment_line_id"),
                                "payment_application_lines", ["application_id", "commitment_line_id"])

    op.add_column("cost_transactions", sa.Column("payment_application_id", sa.UUID(), nullable=True))
    op.create_foreign_key(op.f("fk_cost_transactions_payment_application_id_payment_applications"),
                          "cost_transactions", "payment_applications", ["payment_application_id"], ["id"],
                          ondelete="RESTRICT")
    op.create_index(op.f("ix_cost_transactions_payment_application_id"), "cost_transactions",
                    ["payment_application_id"])
    upgrade_security()


def downgrade() -> None:
    downgrade_security()
    op.drop_index(op.f("ix_cost_transactions_payment_application_id"), table_name="cost_transactions")
    op.drop_constraint(op.f("fk_cost_transactions_payment_application_id_payment_applications"),
                       "cost_transactions", type_="foreignkey")
    op.drop_column("cost_transactions", "payment_application_id")
    # Downgrading removes incoming applications (their schema no longer exists). Ledger entries they posted stay:
    # the ledger is append-only. The lock triggers are suspended only for this delete.
    op.execute("ALTER TABLE payment_applications DISABLE TRIGGER payment_applications_frozen")
    op.execute("ALTER TABLE payment_application_lines DISABLE TRIGGER payment_application_lines_frozen")
    op.execute("DELETE FROM payment_application_lines WHERE application_id IN "
               "(SELECT id FROM payment_applications WHERE commitment_id IS NOT NULL)")
    op.execute("DELETE FROM payment_applications WHERE commitment_id IS NOT NULL")
    op.execute("ALTER TABLE payment_application_lines ENABLE TRIGGER payment_application_lines_frozen")
    op.execute("ALTER TABLE payment_applications ENABLE TRIGGER payment_applications_frozen")
    op.drop_constraint(op.f("uq_payment_application_lines_application_id_commitment_line_id"),
                       "payment_application_lines", type_="unique")
    op.drop_constraint(op.f("ck_payment_application_lines_one_source"), "payment_application_lines", type_="check")
    op.create_check_constraint(op.f("ck_payment_application_lines_one_source"), "payment_application_lines",
                               "(contract_line_id IS NULL) <> (change_order_id IS NULL)")
    op.drop_constraint(op.f("fk_payment_application_lines_commitment_line_id_commitment_lines"),
                       "payment_application_lines", type_="foreignkey")
    op.drop_column("payment_application_lines", "commitment_line_id")
    op.drop_constraint(op.f("uq_payment_applications_commitment_id_number"), "payment_applications", type_="unique")
    op.drop_constraint(op.f("ck_payment_applications_one_target"), "payment_applications", type_="check")
    op.alter_column("payment_applications", "contract_id", existing_type=sa.UUID(), nullable=False)
    op.drop_index(op.f("ix_payment_applications_commitment_id"), table_name="payment_applications")
    op.drop_constraint(op.f("fk_payment_applications_commitment_id_commitments"), "payment_applications",
                       type_="foreignkey")
    op.drop_column("payment_applications", "commitment_id")
