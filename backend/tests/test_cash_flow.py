"""Stage A.4: project cash flow — actual, scheduled (certified, unpaid) and planned cash by month."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.domains.cashflow.service import add_months, even_spread, month_of
from tests.conftest import Account, invite_and_join, make_project

TODAY = date.today()
THIS_MONTH = month_of(TODAY)


def test_even_spread_adds_up_exactly() -> None:
    assert even_spread(D("100.00"), 3) == [D("33.33"), D("33.33"), D("33.34")]
    assert sum(even_spread(D("730000.00"), 3)) == D("730000.00")
    assert even_spread(D("0.00"), 2) == [D("0.00"), D("0.00")]
    assert even_spread(D("5.00"), 0) == []


def _exec(acct: Account, kind: str, rec: dict) -> dict:  # type: ignore[type-arg]
    r = acct.post(f"/api/v1/{kind}/{rec['id']}/execute",
                  json={"executed_date": (TODAY - timedelta(days=90)).isoformat(), "version": rec["version"]})
    assert r.status_code == 200, r.text
    return r.json()


def _app(acct: Account, pid: str, body: dict, amount: str, period_to: date) -> dict:  # type: ignore[type-arg]
    a = acct.post(f"/api/v1/projects/{pid}/payment-applications", json={**body, "period_to": period_to.isoformat()}).json()
    a = acct.put(f"/api/v1/payment-applications/{a['id']}/lines/{a['lines'][0]['id']}", json={"this_period": amount}).json()
    a = acct.post(f"/api/v1/payment-applications/{a['id']}/submit", json={"version": a["version"]}).json()
    return acct.post(f"/api/v1/payment-applications/{a['id']}/certify", json={"version": a["version"]}).json()


def _pay(acct: Account, a: dict) -> dict:  # type: ignore[type-arg]
    r = acct.post(f"/api/v1/payment-applications/{a['id']}/payment", json={"version": a["version"]})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture
def job(owner):  # type: ignore[no-untyped-def]
    p = make_project(owner, planned_completion_date=add_months(THIS_MONTH, 3).isoformat())
    pid = p["id"]
    b = owner.post(f"/api/v1/projects/{pid}/budgets", json={"name": "Original budget"}).json()
    owner.post(f"/api/v1/budgets/{b['id']}/lines", json={"description": "All work", "amount": "800000.00"})
    owner.post(f"/api/v1/budgets/{b['id']}/approve")
    pc = owner.post(f"/api/v1/projects/{pid}/contracts", json={
        "title": "Prime", "contract_form": "lump_sum", "retention_percent": "10", "payment_terms_days": 30}).json()
    pc = _exec(owner, "contracts", owner.post(f"/api/v1/contracts/{pc['id']}/lines",
                                               json={"description": "Works", "amount": "1000000.00"}).json())
    v = owner.post("/api/v1/companies", json={"name": "Granite Civils", "company_type": "subcontractor"}).json()
    sc = owner.post(f"/api/v1/projects/{pid}/commitments", json={
        "commitment_type": "subcontract", "vendor_company_id": v["id"], "title": "Civils", "contract_form": "aia_a401",
        "retention_percent": "5"}).json()
    sc = _exec(owner, "commitments", owner.post(f"/api/v1/commitments/{sc['id']}/lines",
                                                 json={"description": "Civils", "amount": "400000.00"}).json())

    a1 = _pay(owner, _app(owner, pid, {"contract_id": pc["id"]}, "200000.00", TODAY - timedelta(days=1)))
    s1 = _pay(owner, _app(owner, pid, {"commitment_id": sc["id"]}, "100000.00", TODAY))
    for kind, amt in (("actual", "50000.00"), ("accrual", "10000.00")):
        owner.post(f"/api/v1/projects/{pid}/cost-transactions", json={
            "transaction_date": TODAY.isoformat(), "description": f"Site {kind}", "amount": amt, "transaction_type": kind})
    a2 = _app(owner, pid, {"contract_id": pc["id"]}, "100000.00", TODAY)
    f = owner.post(f"/api/v1/projects/{pid}/forecasts", json={"period": THIS_MONTH.isoformat()}).json()
    f = owner.post(f"/api/v1/forecasts/{f['id']}/approve", json={"version": f["version"]}).json()
    return {"owner": owner, "pid": pid, "a1": a1, "s1": s1, "a2": a2, "forecast": f}


def row(cf: dict, m: date) -> dict:  # type: ignore[type-arg]
    return next(x for x in cf["months"] if x["month"] == m.isoformat())


def test_actual_and_scheduled_cash(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid, a2 = job["owner"], job["pid"], job["a2"]
    assert job["a1"]["paid_amount"] == "180000.00" and job["s1"]["paid_amount"] == "95000.00"
    assert a2["certified_amount"] == "90000.00"  # 300,000 less 10% = 270,000 less 180,000 certified before
    cf = owner.get(f"/api/v1/projects/{pid}/cash-flow").json()
    now = row(cf, THIS_MONTH)
    assert (now["actual_in"], now["actual_out_subcontract"], now["actual_out_other"]) == (
        "180000.00", "95000.00", "50000.00")  # accrual excluded; the posted subcontract cost is not double counted
    due_month = month_of(date.fromisoformat(a2["due_date"]))
    assert row(cf, due_month)["scheduled_in"] == "90000.00"
    assert cf["totals"]["scheduled_in"] == "90000.00" and cf["overdue_in"] == "0.00"
    assert cf["months"][-1]["month"] == add_months(THIS_MONTH, 3).isoformat()  # runs to planned completion
    # cumulative = running sum of net; net this month = actual + scheduled + planned for this month
    running = D("0")
    for m in cf["months"]:
        running += D(m["net"])
        assert D(m["cumulative"]) == running
    assert D(cf["totals"]["net"]) == D("180000.00") - D("95000.00") - D("50000.00") + D("90000.00")


def test_spread_remaining_and_edit_plan(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid = job["owner"], job["pid"]
    r = owner.post(f"/api/v1/projects/{pid}/cash-flow/spread")
    assert r.status_code == 200, r.text
    # in: 1,000,000 revenue - 180,000 received - 90,000 certified = 730,000
    # out: 800,000 final cost - 95,000 paid - 50,000 other = 655,000 (accruals are not cash)
    assert r.json() == {"months": 3, "remaining_in": "730000.00", "remaining_out": "655000.00"}
    cf = owner.get(f"/api/v1/projects/{pid}/cash-flow").json()
    plan = [(m["planned_in"], m["planned_out"]) for m in cf["months"] if m["period"] == "future"]
    assert plan == [("243333.33", "218333.33"), ("243333.33", "218333.33"), ("243333.34", "218333.34")]
    assert cf["totals"]["planned_in"] == "730000.00" and cf["totals"]["planned_out"] == "655000.00"

    nxt = add_months(THIS_MONTH, 1).isoformat()
    edited = owner.put(f"/api/v1/projects/{pid}/cash-flow/plan/{nxt}",
                       json={"planned_in": "250000.00", "planned_out": "200000.00", "note": "Client agreed to pay early"})
    assert edited.status_code == 200 and row(edited.json(), add_months(THIS_MONTH, 1))["note"] == "Client agreed to pay early"
    past = add_months(THIS_MONTH, -1).isoformat()
    assert owner.put(f"/api/v1/projects/{pid}/cash-flow/plan/{past}",
                     json={"planned_in": "1.00", "planned_out": "0.00"}).status_code == 422
    assert owner.put(f"/api/v1/projects/{pid}/cash-flow/plan/{nxt}",
                     json={"planned_in": "-1.00", "planned_out": "0.00"}).status_code == 422
    assert owner.put(f"/api/v1/projects/{pid}/cash-flow/plan/{nxt}",
                     json={"planned_in": 1.5, "planned_out": "0.00"}).status_code == 422
    assert owner.put(f"/api/v1/projects/{pid}/cash-flow/plan/{add_months(THIS_MONTH, 1).replace(day=2).isoformat()}",
                     json={"planned_in": "1.00", "planned_out": "0.00"}).status_code == 422
    assert owner.delete(f"/api/v1/projects/{pid}/cash-flow/plan/{nxt}").status_code == 204
    cf = owner.get(f"/api/v1/projects/{pid}/cash-flow").json()
    assert row(cf, add_months(THIS_MONTH, 1))["planned_in"] == "0.00"

    csv = owner.get(f"/api/v1/projects/{pid}/reports/cash-flow", params={"format": "csv"})
    assert csv.status_code == 200 and "cash-flow" in csv.headers["content-disposition"]
    total = next(line for line in csv.content.decode("utf-8-sig").splitlines() if line.startswith("Total"))
    assert total.split(",")[-1] == cf["totals"]["net"]
    assert owner.get(f"/api/v1/projects/{pid}/reports/cash-flow", params={"format": "pdf"}).content.startswith(b"%PDF")
    dash = owner.get("/api/v1/dashboard/summary").json()
    assert dash["cash"][0]["to_date"] == "35000.00"  # 180,000 in - 95,000 - 50,000 out
    assert dash["unavailable_metrics"] == []


def test_spread_needs_forecast_and_completion_and_permissions(client, owner) -> None:  # type: ignore[no-untyped-def]
    p = make_project(owner)
    r = owner.post(f"/api/v1/projects/{p['id']}/cash-flow/spread")
    assert r.status_code == 422 and "forecast" in r.json()["error"]["message"]
    field = invite_and_join(owner, "field_engineer")
    assert field.get(f"/api/v1/projects/{p['id']}/cash-flow").status_code in (403, 404)
    viewer_pm = invite_and_join(owner, "project_manager")
    owner.post(f"/api/v1/projects/{p['id']}/members", json={"user_id": viewer_pm.user_id, "project_role": "project_manager"})
    assert viewer_pm.get(f"/api/v1/projects/{p['id']}/cash-flow").status_code == 200
    executive = invite_and_join(owner, "executive")
    assert executive.put(f"/api/v1/projects/{p['id']}/cash-flow/plan/{add_months(THIS_MONTH, 1).isoformat()}",
                         json={"planned_in": "1.00", "planned_out": "0.00"}).status_code == 403
    from tests.conftest import register
    rival = register(client, org="Rival GC")
    assert rival.get(f"/api/v1/projects/{p['id']}/cash-flow").status_code == 404
