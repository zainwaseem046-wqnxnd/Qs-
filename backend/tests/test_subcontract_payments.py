"""Stage A.2: incoming (subcontractor / supplier) applications, certification and automatic cost posting."""

from __future__ import annotations

import io
from datetime import date, timedelta

import pytest

from tests.conftest import PASSWORD, Account, make_project

TODAY = date.today()
CSV = "code,title,parent_code\n03,Concrete,\n03-100,Footings,03\n05,Metals,\n05-100,Structural steel,05\n"


def _execute(acct: Account, kind: str, rec: dict) -> dict:  # type: ignore[type-arg]
    resp = acct.post(f"/api/v1/{kind}/{rec['id']}/execute",
                     json={"executed_date": (TODAY - timedelta(days=60)).isoformat(), "version": rec["version"]})
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
def job(owner):  # type: ignore[no-untyped-def]
    s = owner.post("/api/v1/cost-code-sets", json={"name": "Codes", "template_key": "masterformat_style"}).json()
    owner.post(f"/api/v1/cost-code-sets/{s['id']}/import", files={"file": ("c.csv", io.BytesIO(CSV.encode()), "text/csv")})
    codes = {c["code"]: c["id"] for c in owner.get(f"/api/v1/cost-code-sets/{s['id']}/codes").json()}
    p = make_project(owner)
    pid = p["id"]
    b = owner.post(f"/api/v1/projects/{pid}/budgets", json={"name": "Original budget", "cost_code_set_id": s["id"]}).json()
    owner.post(f"/api/v1/budgets/{b['id']}/lines", json={"cost_code_id": codes["03-100"], "description": "Footings", "amount": "300000.00"})
    owner.post(f"/api/v1/budgets/{b['id']}/lines", json={"cost_code_id": codes["05-100"], "description": "Steel", "amount": "500000.00"})
    owner.post(f"/api/v1/budgets/{b['id']}/approve")
    vendor = owner.post("/api/v1/companies", json={"name": "Keystone Structures", "company_type": "subcontractor"}).json()
    sc = owner.post(f"/api/v1/projects/{pid}/commitments", json={
        "commitment_type": "subcontract", "vendor_company_id": vendor["id"], "title": "Frame package",
        "contract_form": "aia_a401", "retention_percent": "5", "payment_terms_days": 30}).json()
    owner.post(f"/api/v1/commitments/{sc['id']}/lines", json={"cost_code_id": codes["03-100"], "description": "Footings", "amount": "200000.00"})
    sc = owner.post(f"/api/v1/commitments/{sc['id']}/lines", json={"cost_code_id": codes["05-100"], "description": "Steel frame", "amount": "400000.00"}).json()
    sc = _execute(owner, "commitments", sc)
    co = owner.post("/api/v1/change-orders", json={"target_type": "commitment", "target_id": sc["id"], "title": "Extra bracing"}).json()
    co = owner.post(f"/api/v1/change-orders/{co['id']}/lines", json={"cost_code_id": codes["05-100"], "description": "Bracing", "amount": "20000.00"}).json()
    co = owner.post(f"/api/v1/change-orders/{co['id']}/submit", json={"version": co["version"]}).json()
    assert owner.post(f"/api/v1/change-orders/{co['id']}/approve", json={"version": co["version"], "notes": "ok"}).status_code == 200
    return {"owner": owner, "pid": pid, "sc": sc, "codes": codes, "vendor": vendor}


def new_app(acct: Account, pid: str, sc: dict, period_to: date = TODAY - timedelta(days=1)):  # type: ignore[no-untyped-def,type-arg]
    r = acct.post(f"/api/v1/projects/{pid}/payment-applications",
                  json={"commitment_id": sc["id"], "period_to": period_to.isoformat()})
    assert r.status_code == 201, r.text
    return r.json()


def put_line(acct: Account, app: dict, idx: int, **body):  # type: ignore[no-untyped-def,type-arg]
    r = acct.put(f"/api/v1/payment-applications/{app['id']}/lines/{app['lines'][idx]['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def act(acct: Account, app: dict, action: str, **body):  # type: ignore[no-untyped-def,type-arg]
    return acct.post(f"/api/v1/payment-applications/{app['id']}/{action}", json={"version": app["version"], **body})


def by_code(acct: Account, pid: str) -> dict[str, str]:
    rows = acct.get(f"/api/v1/projects/{pid}/commercial-summary").json()["rows"]
    return {r["code"]: r["cost_to_date"] for r in rows if r["code"]}


def test_certifying_a_subcontract_application_posts_cost_by_cost_code(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid, sc = job["owner"], job["pid"], job["sc"]
    a = new_app(owner, pid, sc)
    assert a["direction"] == "incoming" and a["label"] == f"{sc['number']} application 1"
    assert a["counterparty"] == "Keystone Structures" and a["retention_percent"] == "5.00"
    assert [ln["item"] for ln in a["lines"]] == ["1", "2", "SCO-001"]
    assert a["totals"]["contract_sum_to_date"] == "620000.00"
    put_line(owner, a, 0, percent_to_date="50")  # 100,000 on 03-100
    put_line(owner, a, 1, this_period="80000.00", materials_stored="30000.00")  # 110,000 on 05-100
    a = put_line(owner, a, 2, this_period="5000.00")  # 5,000 on 05-100 (the change's single cost code)
    assert a["totals"]["completed_to_date"] == "215000.00" and a["totals"]["amount_due"] == "204250.00"
    a = act(owner, a, "submit").json()

    cut = act(owner, a, "certify", certified_amount="200000.00", certification_note="Disputed")
    assert cut.status_code == 422 and "return the application to draft" in cut.json()["error"]["details"][0]["message"]
    a = act(owner, a, "certify").json()
    assert a["status"] == "certified" and a["certified_amount"] == "204250.00"

    # gross value (before retention) is the cost; retention withheld is still owed
    assert by_code(owner, pid) == {"03-100": "100000.00", "05-100": "115000.00"}
    ledger = owner.get(f"/api/v1/projects/{pid}/cost-transactions").json()["items"]
    assert {t["amount"] for t in ledger} == {"100000.00", "115000.00"}
    assert all(t["from_application"] and t["commitment_number"] == sc["number"] for t in ledger)
    assert all(t["vendor_name"] == "Keystone Structures" for t in ledger)
    rev = owner.post(f"/api/v1/projects/{pid}/cost-transactions/{ledger[0]['id']}/reverse", json={"reason": "oops"})
    assert rev.status_code == 409 and rev.json()["error"]["code"] == "posted_from_application"

    a = act(owner, a, "payment", paid_amount="200000.00").json()
    assert a["outstanding"] == "4250.00"

    # Application 2: stored steel is installed (30,000 moves from stored to work) and 20,000 more work
    a2 = new_app(owner, pid, sc, period_to=TODAY)
    assert a2["lines"][1]["previous_work"] == "80000.00" and a2["lines"][1]["materials_stored"] == "30000.00"
    a2 = put_line(owner, a2, 1, this_period="50000.00", materials_stored="0.00")
    a2 = act(owner, act(owner, a2, "submit").json(), "certify").json()
    # posted = this period 50,000 + stored 0 - previous stored 30,000 = 20,000 new cost on 05-100
    assert by_code(owner, pid) == {"03-100": "100000.00", "05-100": "135000.00"}
    assert a2["totals"]["previous_certified"] == "204250.00"

    summary = owner.get(f"/api/v1/projects/{pid}/billing-summary").json()
    assert summary["billed_to_date"] is None and summary["certified_to_date"] == "0.00"  # client billing untouched
    sub = summary["subcontract"]
    assert sub["outstanding"] == str(4250 + int(float(a2["certified_amount"]))) + ".00"
    assert sub["retention_held"] == a2["totals"]["retention"]
    dash = owner.get("/api/v1/dashboard/summary").json()["payments"][0]
    assert dash["payable_outstanding"] == sub["outstanding"] and dash["outstanding"] == "0.00"


def test_rules_and_isolation(client, job) -> None:  # type: ignore[no-untyped-def]
    owner, pid, sc = job["owner"], job["pid"], job["sc"]
    both = owner.post(f"/api/v1/projects/{pid}/payment-applications",
                      json={"commitment_id": sc["id"], "contract_id": sc["id"], "period_to": TODAY.isoformat()})
    assert both.status_code == 422
    neither = owner.post(f"/api/v1/projects/{pid}/payment-applications", json={"period_to": TODAY.isoformat()})
    assert neither.status_code == 422
    draft = owner.post(f"/api/v1/projects/{pid}/commitments", json={
        "commitment_type": "purchase_order", "vendor_company_id": job["vendor"]["id"], "title": "Rebar",
        "contract_form": "purchase_order"}).json()
    r = owner.post(f"/api/v1/projects/{pid}/payment-applications",
                   json={"commitment_id": draft["id"], "period_to": TODAY.isoformat()})
    assert r.status_code == 409 and r.json()["error"]["code"] == "contract_not_executed"
    other = make_project(owner)
    assert owner.post(f"/api/v1/projects/{other['id']}/payment-applications",
                      json={"commitment_id": sc["id"], "period_to": TODAY.isoformat()}).status_code == 404

    # A subcontract application and a client application can be open at the same time
    pc = owner.post(f"/api/v1/projects/{pid}/contracts", json={"title": "Prime", "contract_form": "lump_sum"}).json()
    pc = _execute(owner, "contracts", owner.post(f"/api/v1/contracts/{pc['id']}/lines",
                                                  json={"description": "Works", "amount": "900000.00"}).json())
    sub_app = new_app(owner, pid, sc)
    client_app = owner.post(f"/api/v1/projects/{pid}/payment-applications",
                            json={"contract_id": pc["id"], "period_to": TODAY.isoformat()})
    assert client_app.status_code == 201
    assert owner.post(f"/api/v1/projects/{pid}/payment-applications",
                      json={"commitment_id": sc["id"], "period_to": TODAY.isoformat()}).json()["error"]["code"] == "application_open"
    listed = owner.get(f"/api/v1/projects/{pid}/payment-applications", params={"direction": "incoming"}).json()
    assert [x["id"] for x in listed] == [sub_app["id"]]
    by_sc = owner.get(f"/api/v1/projects/{pid}/payment-applications", params={"commitment_id": sc["id"]}).json()
    assert [x["id"] for x in by_sc] == [sub_app["id"]]

    pdf = owner.get(f"/api/v1/payment-applications/{sub_app['id']}/export", params={"format": "pdf"})
    assert pdf.status_code == 200 and f"{sc['number']}-application-1.pdf" in pdf.headers["content-disposition"]

    from tests.conftest import register
    rival = register(client, org="Rival GC")
    assert rival.get(f"/api/v1/payment-applications/{sub_app['id']}").status_code == 404


def test_uk_subcontract_valuation_label(client) -> None:  # type: ignore[no-untyped-def]
    email = "uk-sub@example.com"
    body = client.post("/api/v1/auth/register", json={"full_name": "Alex QS", "email": email, "password": PASSWORD,
                                                      "organization_name": "Thames QS", "country_code": "GB"}).json()
    client.cookies.clear()
    uk = Account(client, email, body["session"]["user"]["id"], body["session"]["memberships"][0]["tenant_id"],
                 body["access_token"])
    p = make_project(uk, delivery_method="traditional", contract_type="jct_sbc")
    v = uk.post("/api/v1/companies", json={"name": "Pennine Ltd", "company_type": "subcontractor"}).json()
    sc = uk.post(f"/api/v1/projects/{p['id']}/commitments", json={
        "commitment_type": "subcontract", "vendor_company_id": v["id"], "title": "Groundworks",
        "contract_form": "jct_sbcsub", "retention_percent": "3", "payment_terms_days": 14}).json()
    sc = _execute(uk, "commitments", uk.post(f"/api/v1/commitments/{sc['id']}/lines",
                                              json={"description": "Works", "amount": "250000.00"}).json())
    a = new_app(uk, p["id"], sc)
    assert a["label"] == f"{sc['number']} valuation 1" and a["currency"] == "GBP"
    assert a["final_payment_date"] is not None and a["pay_less_notice_date"] is not None
