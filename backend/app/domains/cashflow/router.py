import uuid
from datetime import date

from fastapi import APIRouter, Response
from pydantic import Field

from app.api.deps import DB, Ctx
from app.core.money import DecimalOut, MoneyAmount
from app.core.schemas import ApiModel, InputModel
from app.domains.cashflow import service
from app.domains.projects.service import get_project

router = APIRouter(tags=["cash flow"])


class MonthOut(ApiModel):
    month: date
    period: str  # past | current | future
    actual_in: DecimalOut
    actual_out_subcontract: DecimalOut
    actual_out_other: DecimalOut
    scheduled_in: DecimalOut
    scheduled_out: DecimalOut
    planned_in: DecimalOut
    planned_out: DecimalOut
    net: DecimalOut
    cumulative: DecimalOut
    note: str | None


class TotalsOut(ApiModel):
    actual_in: DecimalOut
    actual_out_subcontract: DecimalOut
    actual_out_other: DecimalOut
    scheduled_in: DecimalOut
    scheduled_out: DecimalOut
    planned_in: DecimalOut
    planned_out: DecimalOut
    net: DecimalOut


class CashFlowOut(ApiModel):
    currency: str
    months: list[MonthOut]
    totals: TotalsOut
    overdue_in: DecimalOut
    overdue_out: DecimalOut
    planned_completion_date: date | None
    can_edit: bool


class PlanIn(InputModel):
    planned_in: MoneyAmount = Field(ge=0)
    planned_out: MoneyAmount = Field(ge=0)
    note: str | None = Field(default=None, max_length=300)


class SpreadOut(ApiModel):
    months: int
    remaining_in: DecimalOut
    remaining_out: DecimalOut


@router.get("/projects/{project_id}/cash-flow", response_model=CashFlowOut)
def get_cash_flow(project_id: uuid.UUID, db: DB, ctx: Ctx) -> CashFlowOut:
    project = get_project(db, ctx, project_id)
    return CashFlowOut(**service.cash_flow(db, ctx, project))


@router.put("/projects/{project_id}/cash-flow/plan/{month}", response_model=CashFlowOut)
def set_plan(project_id: uuid.UUID, month: date, body: PlanIn, db: DB, ctx: Ctx) -> CashFlowOut:
    project = get_project(db, ctx, project_id)
    service.set_plan_month(db, ctx, project, month, body.model_dump())
    db.commit()
    return CashFlowOut(**service.cash_flow(db, ctx, project))


@router.delete("/projects/{project_id}/cash-flow/plan/{month}", status_code=204)
def clear_plan(project_id: uuid.UUID, month: date, db: DB, ctx: Ctx) -> Response:
    project = get_project(db, ctx, project_id)
    service.clear_plan_month(db, ctx, project, month)
    db.commit()
    return Response(status_code=204)


@router.post("/projects/{project_id}/cash-flow/spread", response_model=SpreadOut)
def spread(project_id: uuid.UUID, db: DB, ctx: Ctx) -> SpreadOut:
    project = get_project(db, ctx, project_id)
    out = service.spread_remaining(db, ctx, project)
    db.commit()
    return SpreadOut(**out)
