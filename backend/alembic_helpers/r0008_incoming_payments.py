"""Security layer for revision 0008 (frozen): incoming (subcontractor / supplier) applications."""

from __future__ import annotations

from alembic import op
from alembic_helpers.foundation_security import _app_role  # noqa: F401  (kept for parity with other revisions)
from alembic_helpers.r0007_payments import CERTIFICATION
from alembic_helpers.r0007_payments import CONTENT as CONTENT_0007

CONTENT = [*CONTENT_0007[:3], "commitment_id", *CONTENT_0007[3:]]
FKS = [
    ("payment_applications", "commitment_id", "commitments", "NO ACTION"),
    ("payment_application_lines", "commitment_line_id", "commitment_lines", "NO ACTION"),
    ("cost_transactions", "payment_application_id", "payment_applications", "NO ACTION"),
]


def guard_sql(content: list[str]) -> str:
    new_row = ", ".join(f"NEW.{c}" for c in content)
    old_row = ", ".join(f"OLD.{c}" for c in content)
    new_cert = ", ".join(f"NEW.{c}" for c in CERTIFICATION)
    old_cert = ", ".join(f"OLD.{c}" for c in CERTIFICATION)
    return f"""
    CREATE OR REPLACE FUNCTION payment_applications_guard() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF OLD.status = 'paid' THEN
        RAISE EXCEPTION 'application % is paid and cannot be changed', OLD.number;
      END IF;
      IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'draft' THEN
          RAISE EXCEPTION 'only draft applications can be deleted';
        END IF;
        RETURN OLD;
      END IF;
      IF OLD.status = 'draft' THEN
        IF NEW.status NOT IN ('draft', 'submitted') THEN
          RAISE EXCEPTION 'a draft application must be submitted before it is certified';
        END IF;
        RETURN NEW;
      END IF;
      IF ROW({new_row}) IS DISTINCT FROM ROW({old_row}) THEN
        RAISE EXCEPTION 'application % is %; its claim cannot be changed', OLD.number, OLD.status;
      END IF;
      IF OLD.status = 'submitted' AND NEW.status NOT IN ('submitted', 'draft', 'certified') THEN
        RAISE EXCEPTION 'a submitted application must be certified before payment is recorded';
      END IF;
      IF OLD.status = 'certified' THEN
        IF NEW.status NOT IN ('certified', 'paid') THEN
          RAISE EXCEPTION 'a certified application cannot go back';
        END IF;
        IF ROW({new_cert}) IS DISTINCT FROM ROW({old_cert}) THEN
          RAISE EXCEPTION 'the certificate for application % cannot be changed', OLD.number;
        END IF;
      END IF;
      RETURN NEW;
    END $$;
    """


def upgrade_security() -> None:
    ex = op.execute
    ex("ALTER TABLE commitment_lines ADD CONSTRAINT uq_commitment_lines_tenant_id_id UNIQUE (tenant_id, id)")
    for child, column, parent, on_delete in FKS:
        ex(
            f"ALTER TABLE {child} ADD CONSTRAINT fk_{child}_{column}_tenant FOREIGN KEY (tenant_id, {column}) "
            f"REFERENCES {parent} (tenant_id, id) ON DELETE {on_delete}"
        )
    ex(
        "CREATE UNIQUE INDEX uq_payment_applications_one_open_commitment ON payment_applications (commitment_id) "
        "WHERE status IN ('draft', 'submitted')"
    )
    ex(guard_sql(CONTENT))


def downgrade_security() -> None:
    ex = op.execute
    ex(guard_sql(CONTENT_0007))
    ex("DROP INDEX IF EXISTS uq_payment_applications_one_open_commitment")
    for child, column, _parent, _ in FKS:
        ex(f"ALTER TABLE {child} DROP CONSTRAINT IF EXISTS fk_{child}_{column}_tenant")
    ex("ALTER TABLE commitment_lines DROP CONSTRAINT IF EXISTS uq_commitment_lines_tenant_id_id")
