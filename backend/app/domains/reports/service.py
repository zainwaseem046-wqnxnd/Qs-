"""Report builders. Each one reads through the owning domain's service (same permissions, same figures as the screens)
and returns a render.Report. Every export is written to the audit log."""

from __future__ import annotations

import re
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import TenantContext
from app.domains.audit import service as audit
from app.domains.change_orders import service as changes
from app.domains.contracts.service import commercial_summary
from app.domains.cost_management import service as costs
from app.domains.cost_management.models import Forecast
from app.domains.payments import service as payments
from app.domains.payments.models import PaymentApplication
from app.domains.projects.constants import LIVE_STATUSES
from app.domains.projects.models import Project
from app.domains.projects.service import visible_project_ids
from app.domains.reports.render import Column, Report, Section, fmt_date
from app.domains.tenancy.permissions import P

ZERO = Decimal("0.00")
METHODS = {
    "greater_of": "Greater of budget / commitments remaining",
    "budget_remaining": "Budget remaining",
    "committed_remaining": "Commitments remaining",
    "manual": "Manual",
}


def _base(ctx: TenantContext, title: str, currency: str | None, meta: list[tuple[str, str]]) -> Report:
    return Report(title=title, organization=ctx.tenant.name, country=ctx.tenant.country_code, currency=currency,
                  meta=meta)


def _d(ctx: TenantContext, d: date | None) -> str:
    return fmt_date(d, ctx.tenant.country_code)


def _proj(p: Project) -> tuple[str, str]:
    return ("Project", f"{p.number} {p.name}")


def filename(*parts: str, ext: str) -> str:
    stem = "-".join(re.sub(r"[^A-Za-z0-9._-]+", "-", x).strip("-") for x in parts if x)
    return f"{stem[:120] or 'report'}.{ext}"


def log_export(db: Session, ctx: TenantContext, title: str, fmt: str, project_id: uuid.UUID | None,
               entity_type: str, entity_id: uuid.UUID | None) -> None:
    audit.record(
        db, ctx.actor(), action="report.exported", entity_type=entity_type, entity_id=entity_id,
        project_id=project_id, summary=f"{title} exported ({fmt.upper()})",
    )


# --- project reports -----------------------------------------------------------------------------------------------
def cost_report(db: Session, ctx: TenantContext, project: Project) -> Report:
    s = commercial_summary(db, ctx, project)
    cols = [
        Column("code", "Code", width=0.8), Column("title", "Description", width=2.2),
        Column("budget", "Original budget", "money"), Column("budget_changes", "Approved changes", "money"),
        Column("revised_budget", "Revised budget", "money"), Column("committed", "Committed", "money"),
        Column("uncommitted", "Uncommitted", "money"), Column("pending", "Pending", "money"),
        Column("cost_to_date", "Cost to date", "money"),
    ]
    rows = [{**r, "code": r.get("code") or "", "title": r.get("title") or "Unassigned"} for r in s["rows"]]
    r = _base(ctx, "Cost report", project.currency, [_proj(project), ("As at", _d(ctx, date.today()))])
    r.sections.append(Section("Budget vs committed by cost code", cols, rows, {**s["totals"], "code": ""},
                              note="Revised budget = original + approved changes. Uncommitted = revised budget - "
                                   "committed. Pending = draft subcontracts/POs and unapproved changes."))
    forecast = db.scalar(select(Forecast).where(Forecast.project_id == project.id, Forecast.status == "approved")
                         .order_by(Forecast.period.desc()).limit(1)) if ctx.has(P.FORECASTS_VIEW) else None
    if forecast:
        r.sections.append(_forecast_summary_section(forecast))
    if s.get("warnings"):
        r.footnote = " ".join(s["warnings"])
    return r


def _forecast_summary_section(f: Forecast) -> Section:
    earned = payments.earned_revenue(f)
    rows = [
        {"item": "Forecast revenue", "value": f.revenue},
        {"item": "Forecast final cost", "value": f.final_cost},
        {"item": "Forecast gross profit", "value": f.gross_profit},
        {"item": "Earned revenue (cost-to-cost)", "value": earned},
    ]
    return Section(f"Latest approved forecast ({f.period:%B %Y})", [Column("item", "Item", width=2),
                   Column("value", "Amount", "money")], rows,
                   note=f"Margin {f.margin_percent}%" if f.margin_percent is not None else None)


def cost_ledger(db: Session, ctx: TenantContext, project: Project, date_from: date | None, date_to: date | None
                ) -> Report:
    txs, _total, amount = costs.list_transactions(
        db, ctx, project, cost_code_id=None, transaction_type=None, date_from=date_from, date_to=date_to,
        limit=100000, offset=0,
    )
    from app.domains.cost_management.router import _tx_out  # same presentation as the API

    rows = []
    for t in _tx_out(db, list(reversed(txs))):
        rows.append({
            "date": t.transaction_date, "type": t.transaction_type, "code": t.cost_code.code if t.cost_code else "",
            "description": t.description, "reference": t.reference, "vendor": t.vendor_name,
            "commitment": t.commitment_number,
            "status": "Reversal" if t.reverses_id else ("Reversed" if t.reversed else ""),
            "amount": t.amount,
        })
    period = f"{date_from or 'start'} to {date_to or date.today()}"
    r = _base(ctx, "Cost ledger", project.currency, [_proj(project), ("Period", period)])
    r.sections.append(Section("Cost transactions", [
        Column("date", "Date", "date", 0.8), Column("type", "Type", width=0.6), Column("code", "Code", width=0.7),
        Column("description", "Description", width=2.2), Column("reference", "Reference"),
        Column("vendor", "Vendor", width=1.3), Column("commitment", "Commitment", width=0.8),
        Column("status", "Status", width=0.7), Column("amount", "Amount", "money"),
    ], rows, {"description": "Total", "amount": amount},
        note="Entries are never edited or deleted; corrections are reversing entries."))
    return r


def change_register(db: Session, ctx: TenantContext, project: Project) -> Report:
    rows = []
    for co, _p in changes.list_change_orders(db, ctx, project_id=project.id):
        t = changes.target_of(db, co)
        amount, budget = changes.totals(db, co)
        rows.append({
            "number": co.number, "title": co.title,
            "against": f"{t.obj.number} {changes.counterparty_name(db, t) or ''}".strip(),
            "status": co.status.replace("_", " "), "reason": co.reason.replace("_", " "),
            "notified": co.notified_date, "due": co.response_due_date,
            "overdue": "Overdue" if changes.is_overdue(co) else "", "amount": amount,
            "budget": budget if co.contract_id else None, "approved": co.approved_amount,
        })
    approved = sum((x["approved"] or ZERO for x in rows), ZERO)
    title = "Variation register" if ctx.tenant.country_code == "GB" else "Change order register"
    r = _base(ctx, title, project.currency, [_proj(project), ("As at", _d(ctx, date.today()))])
    r.sections.append(Section(title, [
        Column("number", "No.", width=0.7), Column("title", "Title", width=2), Column("against", "Against", width=1.4),
        Column("status", "Status", width=0.7), Column("reason", "Reason", width=1),
        Column("notified", "Notified", "date", 0.8), Column("due", "Response due", "date", 0.8),
        Column("overdue", "", width=0.6),
        Column("amount", "Value", "money"), Column("budget", "Budget adj.", "money"),
        Column("approved", "Approved", "money"),
    ], rows, {"title": "Total approved", "approved": approved}))
    return r


def forecast_report(db: Session, ctx: TenantContext, project: Project, f: Forecast) -> Report:
    result = costs.compute(db, ctx, project, f)
    t = result["totals"]
    rows = [{
        "code": x["code"].code if x["code"] else "", "title": x["code"].title if x["code"] else "Unassigned",
        "method": METHODS.get(x["line"].method, x["line"].method), "revised_budget": x["result"].revised_budget,
        "committed": x["result"].committed, "cost_to_date": x["result"].cost_to_date,
        "cost_to_complete": x["result"].cost_to_complete, "final_cost": x["result"].final_cost,
        "variance": x["result"].variance,
    } for x in result["lines"]]
    approved = f.status == "approved" and f.approved_at
    status = f"Approved {f.approved_at:%Y-%m-%d}" if approved else "DRAFT - live figures"
    r = _base(ctx, f"Forecast {f.period:%B %Y}", f.currency, [_proj(project), ("Status", status),
              ("Cost to date as at", _d(ctx, costs.period_end(f.period)))])
    r.sections.append(Section("Summary", [Column("item", "Item", width=2), Column("value", "Amount", "money")], [
        {"item": "Revised contract sum", "value": result["revised_contract"]},
        {"item": "Revenue adjustment", "value": f.revenue_adjustment},
        {"item": "Forecast revenue", "value": t.revenue},
        {"item": "Cost to date", "value": t.cost_to_date},
        {"item": "Cost to complete", "value": t.cost_to_complete},
        {"item": "Forecast final cost", "value": t.final_cost},
        {"item": "Variance to revised budget", "value": t.variance},
        {"item": "Forecast gross profit", "value": t.gross_profit},
        {"item": "Earned revenue (cost-to-cost)", "value": t.earned_revenue},
    ], note=f"Margin {t.margin_percent if t.margin_percent is not None else '-'}%; percent complete "
            f"{t.percent_complete if t.percent_complete is not None else '-'}%."
            + (f" Revenue adjustment basis: {f.revenue_adjustment_note}" if f.revenue_adjustment_note else "")))
    r.sections.append(Section("By cost code", [
        Column("code", "Code", width=0.7), Column("title", "Description", width=1.8),
        Column("method", "Method", width=1.6), Column("revised_budget", "Revised budget", "money"),
        Column("committed", "Committed", "money"), Column("cost_to_date", "Cost to date", "money"),
        Column("cost_to_complete", "To complete", "money"), Column("final_cost", "Final cost", "money"),
        Column("variance", "Variance", "money"),
    ], rows, {"title": "Total", "revised_budget": t.revised_budget, "committed": t.committed,
              "cost_to_date": t.cost_to_date, "cost_to_complete": t.cost_to_complete, "final_cost": t.final_cost,
              "variance": t.variance}))
    r.footnote = ("Final cost = cost to date + cost to complete. Variance = revised budget - final cost. "
                  "Margin = gross profit / revenue.")
    return r


def payment_report(db: Session, ctx: TenantContext, project: Project, a: PaymentApplication) -> Report:
    target = payments.target_of(db, a)
    contract = target.obj
    result = payments.compute(db, a)
    t = result["totals"]
    uk = ctx.tenant.country_code == "GB"
    label = payments.app_label(ctx, a, target)
    ret = "Retention" if uk else "Retainage"
    meta = [
        _proj(project), ("Subcontract / PO" if target.incoming else "Contract", f"{contract.number} {contract.title}"),
        ("Status", a.status.upper() if a.status != "draft" else "DRAFT - not submitted"),
        ("Valuation date" if uk else "Period to", _d(ctx, a.period_to)),
        ("Application date", _d(ctx, a.application_date)),
    ]
    if a.due_date:
        meta.append(("Due date", _d(ctx, a.due_date)))
    if a.final_payment_date:
        meta.append(("Final date for payment", _d(ctx, a.final_payment_date)))
    if a.pay_less_notice_date:
        meta.append(("Pay-less notice by", _d(ctx, a.pay_less_notice_date)))
    r = _base(ctx, label, a.currency, meta)
    summary = [
        ("1", "Original contract sum", t.original_sum),
        ("2", "Net change by approved changes", t.net_changes),
        ("3", "Contract sum to date (1 + 2)", t.contract_sum_to_date),
        ("4", "Total completed and stored to date", t.completed_to_date),
        ("5", f"{ret} ({a.retention_percent}%)", t.retention),
        ("6", f"Total earned less {ret.lower()} (4 - 5)", t.earned_less_retention),
        ("7", "Less previous certificates for payment", t.previous_certified),
        ("8", "Current payment due (6 - 7)", t.amount_due),
        ("9", f"Balance to finish, including {ret.lower()} (3 - 6)", t.balance_to_finish),
    ]
    if a.certified_amount is not None:
        when = _d(ctx, a.certified_date)
        summary.append(("", f"Certified {when}", a.certified_amount))
    if a.paid_amount is not None:
        summary.append(("", f"Paid {_d(ctx, a.paid_date)}", a.paid_amount))
    r.sections.append(Section("Summary", [Column("line", "Line", width=0.4), Column("item", "Item", width=3),
                                          Column("value", "Amount", "money", 1.2)],
                              [{"line": n, "item": i, "value": v} for n, i, v in summary],
                              note=f"Certifier's note: {a.certification_note}" if a.certification_note else None))
    r.sections.append(Section("Schedule of values", [
        Column("item", "Item", width=0.6), Column("description", "Description", width=2),
        Column("scheduled_value", "Scheduled value", "money"), Column("previous_work", "Previous", "money"),
        Column("this_period", "This period", "money"), Column("materials_stored", "Stored", "money"),
        Column("completed_to_date", "Completed & stored", "money"), Column("percent", "%", "percent", 0.6),
        Column("balance_to_finish", "Balance", "money"), Column("retention", ret, "money"),
    ], [{"item": ln.item, "description": ln.description, "percent": res.percent_complete, **{
        k: getattr(res, k) for k in ("scheduled_value", "previous_work", "this_period", "materials_stored",
                                     "completed_to_date", "balance_to_finish", "retention")}}
        for ln, res in result["lines"]],
        {"description": "Total", "scheduled_value": t.contract_sum_to_date, "completed_to_date": t.completed_to_date,
         "percent": t.percent_complete, "retention": t.retention}))
    r.footnote = ("Figures follow the familiar G702/G703 layout for reference; this is not an AIA document. "
                  f"{ret} is calculated per line and rounded once.")
    return r


# --- portfolio -----------------------------------------------------------------------------------------------------
def portfolio(db: Session, ctx: TenantContext) -> Report:
    ctx.require(P.DASHBOARD_VIEW)
    ctx.require(P.PROJECTS_FINANCIALS_VIEW)
    stmt = select(Project).where(Project.archived_at.is_(None), Project.status.in_(LIVE_STATUSES))
    if not ctx.has(P.PROJECTS_VIEW_ALL):
        stmt = stmt.where(Project.id.in_(visible_project_ids(ctx)))
    projects = list(db.scalars(stmt.order_by(Project.number)))
    rows: list[dict[str, Any]] = []
    for p in projects:
        row: dict[str, Any] = {"number": p.number, "name": p.name, "status": p.status.replace("_", " "),
                               "currency": p.currency}
        if ctx.has(P.CONTRACTS_VIEW):
            row["contract"] = costs.revised_contract_sum(db, p.id)
        if ctx.has(P.BUDGETS_VIEW) or ctx.has(P.COMMITMENTS_VIEW):
            s = commercial_summary(db, ctx, p)["totals"]
            row.update(budget=s["revised_budget"], committed=s["committed"], cost_to_date=s["cost_to_date"])
        if ctx.has(P.FORECASTS_VIEW):
            f = db.scalar(select(Forecast).where(Forecast.project_id == p.id, Forecast.status == "approved")
                          .order_by(Forecast.period.desc()).limit(1))
            if f:
                row.update(final_cost=f.final_cost, gross_profit=f.gross_profit, margin=f.margin_percent,
                           period=f.period)
        if ctx.has(P.PAYMENTS_VIEW):
            b = payments.billing_summary(db, ctx, p)
            row.update(billed=b["billed_to_date"], outstanding=b["outstanding"], over_under=(
                None if b["over_billed"] is None else b["over_billed"] - b["under_billed"]))
        rows.append(row)
    currencies = {p.currency for p in projects}
    total = None
    if len(currencies) == 1 and rows:
        total = {"name": "Total"}
        for k in ("contract", "budget", "committed", "cost_to_date", "final_cost", "gross_profit", "billed",
                  "outstanding"):
            vals = [x[k] for x in rows if x.get(k) is not None]
            total[k] = sum(vals, ZERO) if vals else None
    r = _base(ctx, "Portfolio report", currencies.pop() if len(currencies) == 1 else None,
              [("Projects", str(len(rows))), ("As at", _d(ctx, date.today()))])
    r.sections.append(Section("Live projects", [
        Column("number", "No.", width=0.6), Column("name", "Project", width=1.8), Column("status", "Status", width=0.9),
        Column("currency", "Cur.", width=0.4), Column("contract", "Revised contract", "money"),
        Column("budget", "Revised budget", "money"), Column("committed", "Committed", "money"),
        Column("cost_to_date", "Cost to date", "money"), Column("final_cost", "Forecast final cost", "money"),
        Column("gross_profit", "Forecast GP", "money"), Column("margin", "Margin", "percent", 0.6),
        Column("billed", "Billed to date", "money"), Column("outstanding", "Outstanding", "money"),
        Column("over_under", "Over (+) / under (-) billed", "money"),
    ], rows, total, note="Forecast figures come from each project's latest approved forecast; blank means none yet. "
                         "Amounts are in each project's currency and are only totalled when all projects share one."))
    return r


def cash_flow_report(db: Session, ctx: TenantContext, project: Project) -> Report:
    from app.domains.cashflow import service as cash

    cf = cash.cash_flow(db, ctx, project)
    rows = [{**m, "month": m["month"].strftime("%b %Y"), "period": m["period"]} for m in cf["months"]]
    r = _base(ctx, "Cash flow", project.currency, [_proj(project), ("As at", _d(ctx, date.today()))])
    r.sections.append(Section("Cash flow by month", [
        Column("month", "Month", width=0.8), Column("period", "", width=0.6),
        Column("actual_in", "Received", "money"), Column("actual_out_subcontract", "Paid to subcontractors", "money"),
        Column("actual_out_other", "Other costs", "money"), Column("scheduled_in", "Certified in", "money"),
        Column("scheduled_out", "Certified out", "money"), Column("planned_in", "Planned in", "money"),
        Column("planned_out", "Planned out", "money"), Column("net", "Net", "money"),
        Column("cumulative", "Cumulative", "money"),
    ], rows, {"month": "Total", **{k: cf["totals"][k] for k in cf["totals"] if k != "net"}, "net": cf["totals"]["net"],
              "cumulative": cf["totals"]["net"]},
        note="Past months: actual cash only. Current and future months: actual to date + certified-but-unpaid "
             "(in the month it falls due) + the plan. Other costs are ledger actuals by ledger date; "
             "accruals excluded."))
    if cf["overdue_in"] or cf["overdue_out"]:
        r.footnote = f"Overdue: {cf['overdue_in']} due from the client, {cf['overdue_out']} due to subcontractors."
    return r
