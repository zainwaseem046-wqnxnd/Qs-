import uuid
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response

from app.api.deps import DB, Ctx
from app.domains.cost_management import service as costs
from app.domains.payments import service as payments
from app.domains.projects.service import get_project
from app.domains.reports import render, service
from app.domains.reports.render import Report

router = APIRouter(tags=["reports"])
Fmt = Annotated[Literal["csv", "xlsx", "pdf"], Query(alias="format")]


def _send(report: Report, fmt: str, name: str) -> Response:
    body = render.render(report, fmt)  # type: ignore[arg-type]
    return Response(
        content=body,
        media_type=render.MEDIA_TYPES[fmt],
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/projects/{project_id}/reports/cost-report")
def cost_report(project_id: uuid.UUID, db: DB, ctx: Ctx, fmt: Fmt = "pdf") -> Response:
    project = get_project(db, ctx, project_id)
    r = service.cost_report(db, ctx, project)
    service.log_export(db, ctx, r.title, fmt, project.id, "project", project.id)
    db.commit()
    return _send(r, fmt, service.filename(project.number, "cost-report", date.today().isoformat(), ext=fmt))


@router.get("/projects/{project_id}/reports/cost-ledger")
def cost_ledger(project_id: uuid.UUID, db: DB, ctx: Ctx, fmt: Fmt = "csv", date_from: date | None = None,
                date_to: date | None = None) -> Response:
    project = get_project(db, ctx, project_id)
    r = service.cost_ledger(db, ctx, project, date_from, date_to)
    service.log_export(db, ctx, r.title, fmt, project.id, "project", project.id)
    db.commit()
    return _send(r, fmt, service.filename(project.number, "cost-ledger", date.today().isoformat(), ext=fmt))


@router.get("/projects/{project_id}/reports/change-register")
def change_register(project_id: uuid.UUID, db: DB, ctx: Ctx, fmt: Fmt = "pdf") -> Response:
    project = get_project(db, ctx, project_id)
    r = service.change_register(db, ctx, project)
    service.log_export(db, ctx, r.title, fmt, project.id, "project", project.id)
    db.commit()
    name = "variation-register" if ctx.tenant.country_code == "GB" else "change-order-register"
    return _send(r, fmt, service.filename(project.number, name, date.today().isoformat(), ext=fmt))


@router.get("/projects/{project_id}/reports/cash-flow")
def cash_flow(project_id: uuid.UUID, db: DB, ctx: Ctx, fmt: Fmt = "xlsx") -> Response:
    project = get_project(db, ctx, project_id)
    r = service.cash_flow_report(db, ctx, project)
    service.log_export(db, ctx, r.title, fmt, project.id, "project", project.id)
    db.commit()
    return _send(r, fmt, service.filename(project.number, "cash-flow", date.today().isoformat(), ext=fmt))


@router.get("/forecasts/{forecast_id}/export")
def forecast_export(forecast_id: uuid.UUID, db: DB, ctx: Ctx, fmt: Fmt = "pdf") -> Response:
    f, project = costs.get_forecast(db, ctx, forecast_id)
    r = service.forecast_report(db, ctx, project, f)
    service.log_export(db, ctx, r.title, fmt, project.id, "forecast", f.id)
    db.commit()
    return _send(r, fmt, service.filename(project.number, "forecast", f"{f.period:%Y-%m}", ext=fmt))


@router.get("/payment-applications/{app_id}/export")
def payment_export(app_id: uuid.UUID, db: DB, ctx: Ctx, fmt: Fmt = "pdf") -> Response:
    a, project = payments.get_application(db, ctx, app_id)
    r = service.payment_report(db, ctx, project, a)
    service.log_export(db, ctx, r.title, fmt, project.id, "payment_application", a.id)
    db.commit()
    kind = "valuation" if ctx.tenant.country_code == "GB" else "pay-application"
    if a.commitment_id:
        sub = payments.target_of(db, a).obj.number
        return _send(r, fmt, service.filename(project.number, sub, f"{kind.split('-')[-1]}-{a.number}", ext=fmt))
    return _send(r, fmt, service.filename(project.number, f"{kind}-{a.number}", ext=fmt))


@router.get("/reports/portfolio")
def portfolio(db: DB, ctx: Ctx, fmt: Fmt = "xlsx") -> Response:
    r = service.portfolio(db, ctx)
    service.log_export(db, ctx, r.title, fmt, None, "tenant", ctx.tenant_id)
    db.commit()
    return _send(r, fmt, service.filename("portfolio-report", date.today().isoformat(), ext=fmt))
