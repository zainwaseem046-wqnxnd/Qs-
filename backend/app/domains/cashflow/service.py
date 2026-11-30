"""Project cash flow by month — what has been paid, what is certified and due, and the user's plan.

Definitions (project currency, exact decimals):
    actual in            client payments received (outgoing applications, by paid date)
    actual out           payments made on subcontractor / supplier applications (by paid date)
                         + other actual costs in the ledger not posted from an application (by ledger date;
                           accruals excluded — they are not cash)
    scheduled in / out   certified but unpaid applications, in the month of their final date for payment (or due
                         date); anything already overdue is shown in the current month and flagged
    planned in / out     the user's cash-flow plan for future months (editable; never derived silently)

Net = in - out. Past months use actuals only. The current month uses actuals to date + scheduled + planned. Future
months use scheduled + planned. Cumulative is the running total.

The "spread remaining" helper fills the plan evenly between next month and planned completion from the latest
APPROVED forecast: remaining in = forecast revenue - received - scheduled in; remaining out = forecast final cost -
paid - scheduled out (never negative). Even spread: each month gets the amount divided by the number of months,
rounded down to the cent, and the last month takes the remainder, so the plan adds up exactly.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import ROUND_DOWN, Decimal
from typing import Any

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext
from app.core.errors import Conflict, ValidationFailed
from app.domains.audit import service as audit
from app.domains.cashflow.models import CashFlowPlanLine
from app.domains.cost_management.models import CostTransaction, Forecast
from app.domains.payments.models import PaymentApplication
from app.domains.projects.models import Project
from app.domains.tenancy.permissions import P

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
MAX_MONTHS = 120


def month_of(d: date) -> date:
    return d.replace(day=1)


def add_months(m: date, n: int) -> date:
    y, mm = divmod(m.month - 1 + n, 12)
    return date(m.year + y, mm + 1, 1)


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month


def even_spread(amount: Decimal, n: int) -> list[Decimal]:
    """Split amount into n monthly parts that add up exactly (last part takes the remainder)."""
    if n <= 0:
        return []
    part = (amount / n).quantize(CENT, rounding=ROUND_DOWN)
    return [part] * (n - 1) + [amount - part * (n - 1)]


def _assert_live(project: Project) -> None:
    if project.archived_at is not None:
        raise Conflict("Archived projects are read-only", code="project_archived")


def _apps(db: Session, project_id: Any, incoming: bool) -> list[PaymentApplication]:
    col = PaymentApplication.commitment_id if incoming else PaymentApplication.contract_id
    return list(db.scalars(select(PaymentApplication).where(PaymentApplication.project_id == project_id,
                                                            col.is_not(None),
                                                            PaymentApplication.status.in_(("certified", "paid")))))


def _positions(db: Session, project: Project) -> dict[str, Any]:
    today = date.today()
    current = month_of(today)
    flows: dict[date, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: ZERO))
    overdue = {"in": ZERO, "out": ZERO}
    for incoming in (False, True):
        side = "out" if incoming else "in"
        for a in _apps(db, project.id, incoming):
            if a.status == "paid" and a.paid_date:
                flows[month_of(a.paid_date)][f"actual_{side}" if not incoming else "actual_out_subcontract"] += (
                    a.paid_amount or ZERO)
            elif a.status == "certified":
                when = a.final_payment_date or a.due_date or today
                amount = a.certified_amount or ZERO
                if when < today:
                    overdue[side] += amount
                flows[max(month_of(when), current)][f"scheduled_{side}"] += amount
    bucket = func.date_trunc(literal_column("'month'"), CostTransaction.transaction_date)
    other = db.execute(
        select(bucket, func.coalesce(func.sum(CostTransaction.amount), 0))
        .where(CostTransaction.project_id == project.id, CostTransaction.transaction_type == "actual",
               CostTransaction.payment_application_id.is_(None))
        .group_by(bucket)
    ).all()
    for m, amount in other:
        flows[m.date() if hasattr(m, "date") else m]["actual_out_other"] += Decimal(amount)
    for ln in db.scalars(select(CashFlowPlanLine).where(CashFlowPlanLine.project_id == project.id)):
        flows[ln.month]["planned_in"] += ln.planned_in
        flows[ln.month]["planned_out"] += ln.planned_out
    return {"flows": flows, "overdue": overdue, "current": current}


def cash_flow(db: Session, ctx: TenantContext, project: Project) -> dict[str, Any]:
    ctx.require(P.FORECASTS_VIEW)
    pos = _positions(db, project)
    flows, current = pos["flows"], pos["current"]
    end = current
    if project.planned_completion_date:
        end = max(end, month_of(project.planned_completion_date))
    if flows:
        end = max(end, max(flows))
    start = min([current, *flows]) if flows else current
    if months_between(start, end) >= MAX_MONTHS:
        start = add_months(end, -(MAX_MONTHS - 1))
    plan = {ln.month: ln for ln in db.scalars(
        select(CashFlowPlanLine).where(CashFlowPlanLine.project_id == project.id))}
    rows, cumulative = [], ZERO
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    m = start
    keys = ("actual_in", "actual_out_subcontract", "actual_out_other", "scheduled_in", "scheduled_out",
            "planned_in", "planned_out")
    while m <= end:
        f = flows.get(m, {})
        v = {k: Decimal(f.get(k, ZERO)).quantize(CENT) for k in keys}
        actual = v["actual_in"] - v["actual_out_subcontract"] - v["actual_out_other"]
        projected = v["scheduled_in"] - v["scheduled_out"] + v["planned_in"] - v["planned_out"]
        net = actual if m < current else actual + projected
        cumulative += net
        for k in keys:
            totals[k] += v[k]
        rows.append({"month": m, **v, "net": net, "cumulative": cumulative,
                     "period": "past" if m < current else ("current" if m == current else "future"),
                     "note": plan[m].note if m in plan else None})
        m = add_months(m, 1)
    return {
        "currency": project.currency,
        "months": rows,
        "totals": {**{k: totals[k] for k in keys}, "net": cumulative},
        "overdue_in": pos["overdue"]["in"],
        "overdue_out": pos["overdue"]["out"],
        "planned_completion_date": project.planned_completion_date,
        "can_edit": ctx.has(P.FORECASTS_EDIT) and project.archived_at is None,
    }


def set_plan_month(db: Session, ctx: TenantContext, project: Project, month: date, data: dict[str, Any]) -> None:
    ctx.require(P.FORECASTS_EDIT)
    _assert_live(project)
    if month.day != 1:
        raise ValidationFailed("Invalid input", details=[{"field": "month", "message": "Use the first of the month"}])
    if month < month_of(date.today()):
        raise ValidationFailed("Past months show actual cash; plan the current or future months only")
    ln = db.scalar(select(CashFlowPlanLine).where(CashFlowPlanLine.project_id == project.id,
                                                  CashFlowPlanLine.month == month))
    previous = (ln.planned_in, ln.planned_out) if ln else (None, None)
    if ln is None:
        ln = CashFlowPlanLine(tenant_id=ctx.tenant_id, project_id=project.id, month=month)
        db.add(ln)
    ln.planned_in, ln.planned_out = data["planned_in"], data["planned_out"]
    ln.note = (data.get("note") or "").strip() or None
    ln.updated_by_id = ctx.user_id
    db.flush()
    audit.record(db, ctx.actor(), action="cash_flow.plan_updated", entity_type="project", entity_id=project.id,
                 project_id=project.id, summary=f"Cash-flow plan for {month:%B %Y} updated",
                 changes={"planned_in": {"from": previous[0], "to": ln.planned_in},
                          "planned_out": {"from": previous[1], "to": ln.planned_out}})


def clear_plan_month(db: Session, ctx: TenantContext, project: Project, month: date) -> None:
    ctx.require(P.FORECASTS_EDIT)
    _assert_live(project)
    ln = db.scalar(select(CashFlowPlanLine).where(CashFlowPlanLine.project_id == project.id,
                                                  CashFlowPlanLine.month == month))
    if ln is not None:
        db.delete(ln)
        db.flush()
        audit.record(db, ctx.actor(), action="cash_flow.plan_cleared", entity_type="project", entity_id=project.id,
                     project_id=project.id, summary=f"Cash-flow plan for {month:%B %Y} cleared")


def spread_remaining(db: Session, ctx: TenantContext, project: Project) -> dict[str, Any]:
    """Replace the plan for next month .. planned completion with an even spread of what remains (see module doc)."""
    ctx.require(P.FORECASTS_EDIT)
    _assert_live(project)
    forecast = db.scalar(select(Forecast).where(Forecast.project_id == project.id, Forecast.status == "approved")
                         .order_by(Forecast.period.desc()).limit(1))
    if forecast is None or forecast.revenue is None or forecast.final_cost is None:
        raise ValidationFailed("Approve a forecast first: the plan is spread from its revenue and final cost")
    if not project.planned_completion_date:
        raise ValidationFailed("Set the project's planned completion date first")
    first = add_months(month_of(date.today()), 1)
    last = month_of(project.planned_completion_date)
    if last < first:
        raise ValidationFailed("Planned completion must be after the current month to spread the remaining cash")
    n = months_between(first, last) + 1
    pos = _positions(db, project)
    sums: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for f in pos["flows"].values():
        for k, v in f.items():
            sums[k] += v
    remaining_in = max(forecast.revenue - sums["actual_in"] - sums["scheduled_in"], ZERO)
    remaining_out = max(forecast.final_cost - sums["actual_out_subcontract"] - sums["actual_out_other"]
                        - sums["scheduled_out"], ZERO)
    for ln in db.scalars(select(CashFlowPlanLine).where(CashFlowPlanLine.project_id == project.id,
                                                        CashFlowPlanLine.month >= first)):
        db.delete(ln)
    db.flush()
    note = f"Even spread from the {forecast.period:%B %Y} forecast"
    for i, (pin, pout) in enumerate(zip(even_spread(remaining_in, n), even_spread(remaining_out, n), strict=True)):
        db.add(CashFlowPlanLine(tenant_id=ctx.tenant_id, project_id=project.id, month=add_months(first, i),
                                planned_in=pin, planned_out=pout, note=note, updated_by_id=ctx.user_id))
    db.flush()
    audit.record(db, ctx.actor(), action="cash_flow.plan_spread", entity_type="project", entity_id=project.id,
                 project_id=project.id, summary=f"Cash-flow plan spread over {n} months",
                 changes={"remaining_in": remaining_in, "remaining_out": remaining_out, "months": n})
    return {"months": n, "remaining_in": remaining_in, "remaining_out": remaining_out}
