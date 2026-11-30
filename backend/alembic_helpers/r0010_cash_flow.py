"""Security layer for revision 0010 (frozen): RLS, tenant-consistent FK and grants for the cash-flow plan.
Permissions reuse forecasts.view / forecasts.edit (cash flow is part of the forecast)."""

from __future__ import annotations

from alembic import op
from alembic_helpers.foundation_security import _app_role


def upgrade_security() -> None:
    app = _app_role()
    ex = op.execute
    ex("ALTER TABLE cash_flow_plan_lines ADD CONSTRAINT fk_cash_flow_plan_lines_project_id_tenant "
       "FOREIGN KEY (tenant_id, project_id) REFERENCES projects (tenant_id, id) ON DELETE CASCADE")
    ex("ALTER TABLE cash_flow_plan_lines ENABLE ROW LEVEL SECURITY")
    ex("CREATE POLICY tenant_isolation ON cash_flow_plan_lines USING (tenant_id = app_current_tenant()) "
       "WITH CHECK (tenant_id = app_current_tenant())")
    ex(f"GRANT SELECT, INSERT, UPDATE, DELETE ON cash_flow_plan_lines TO {app}")


def downgrade_security() -> None:
    op.execute("ALTER TABLE cash_flow_plan_lines DROP CONSTRAINT IF EXISTS fk_cash_flow_plan_lines_project_id_tenant")
