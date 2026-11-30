"""Stage A.3: retention release — completion milestones, release applications, retention register."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from tests.conftest import Account, invite_and_join, make_project

TODAY = date.today()
SIGNED = TODAY - timedelta(days=200)


def _add_months(d: date, n: int) -> date:
    import calendar

    y, m = divmod(d.month - 1 + n, 12)
    return d.replace(year=d.year + y, month=m + 1, day=min(d.day, calendar.monthrange(d.year + y, m + 1)[1]))


@pytest.fixture
def job(owner):  # type: ignore[no-untyped-def]
    p = make_project(owner)
    pc = owner.post(f"/api/v1/projects/{p['id']}/contracts", json={
        "title": "Prime", "contract_form": "lump_sum", "retention_percent": "10", "defects_period_months": 12}).json()
    pc = owner.post(f"/api/v1/contracts/{pc['id']}/lines", json={"description": "Works", "amount": "1000000.00"}).json()
    pc = owner.post(f"/api/v1/contracts/{pc['id']}/execute",
                    json={"executed_date": SIGNED.isoformat(), "version": pc["version"]}).json()
    return {"owner": owner, "pid": p["id"], "pc": pc}


def app_for(acct: Account, pid: str, pc: dict, period_to: date, **kw):  # type: ignore[no-untyped-def,type-arg]
    return acct.post(f"/api/v1/projects/{pid}/payment-applications",
                     json={"contract_id": pc["id"], "period_to": period_to.isoformat(), **kw})


def act(acct: Account, a: dict, action: str, **body):  # type: ignore[no-untyped-def,type-arg]
    r = acct.post(f"/api/v1/payment-applications/{a['id']}/{action}", json={"version": a["version"], **body})
    assert r.status_code == 200, r.text
    return r.json()


def first_certified(acct: Account, pid: str, pc: dict) -> dict:  # type: ignore[type-arg]
    a = app_for(acct, pid, pc, TODAY - timedelta(days=30)).json()
    a = acct.put(f"/api/v1/payment-applications/{a['id']}/lines/{a['lines'][0]['id']}",
                 json={"this_period": "400000.00"}).json()
    return act(acct, act(acct, a, "submit"), "certify")


def test_half_release_at_practical_completion_then_register(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid, pc = job["owner"], job["pid"], job["pc"]
    a1 = first_certified(owner, pid, pc)
    assert a1["totals"]["retention"] == "40000.00" and a1["certified_amount"] == "360000.00"

    refused = app_for(owner, pid, pc, TODAY - timedelta(days=1), retention_release="half")
    assert refused.status_code == 422 and "practical completion" in refused.json()["error"]["message"]

    pc_date = TODAY - timedelta(days=5)
    pc = owner.put(f"/api/v1/contracts/{pc['id']}/milestones",
                   json={"version": pc["version"], "practical_completion_date": pc_date.isoformat()}).json()
    assert pc["defects_end_date"] == _add_months(pc_date, 12).isoformat()  # from the 12-month defects period
    reg = owner.get(f"/api/v1/projects/{pid}/retention").json()
    assert reg[0]["held"] == "40000.00" and reg[0]["released"] == "0.00"
    assert reg[0]["next_release"] == "Half at substantial completion" and reg[0]["release_overdue"] is True

    a2 = app_for(owner, pid, pc, TODAY - timedelta(days=1), retention_release="half").json()
    assert a2["retention_percent"] == "5.00" and a2["reference_retention_percent"] == "10.00"
    assert a2["retention_note"].startswith("Release of half")
    t = a2["totals"]  # no new work: the release alone is due
    assert (t["completed_to_date"], t["retention"], t["previous_certified"], t["amount_due"]) == (
        "400000.00", "20000.00", "360000.00", "20000.00")
    a2 = act(owner, a2, "submit")
    reg = owner.get(f"/api/v1/projects/{pid}/retention").json()[0]
    assert (reg["current_rate"], reg["held"], reg["released"]) == ("5.00", "20000.00", "20000.00")
    assert reg["next_release"] == "Remainder at end of warranty period" and reg["release_overdue"] is False
    assert reg["next_release_due"] == _add_months(pc_date, 12).isoformat()

    engine = create_engine(get_settings().migration_database_url)
    with engine.connect() as conn:
        with pytest.raises(DBAPIError, match="claim cannot be changed"):
            conn.execute(text(f"UPDATE payment_applications SET retention_note = 'x' WHERE id = '{a2['id']}'"))
        conn.rollback()
    engine.dispose()


def test_rate_rules(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid, pc = job["owner"], job["pid"], job["pc"]
    full = app_for(owner, pid, pc, TODAY, retention_release="full")
    assert full.status_code == 422 and "defects period" in full.json()["error"]["message"]
    a = app_for(owner, pid, pc, TODAY).json()
    assert a["retention_percent"] == "10.00"
    over = owner.patch(f"/api/v1/payment-applications/{a['id']}", json={"version": a["version"], "retention_percent": "12"})
    assert over.status_code == 422 and "contract rate" in over.json()["error"]["details"][0]["message"]
    a = owner.patch(f"/api/v1/payment-applications/{a['id']}", json={"version": a["version"], "retention_percent": "7.5"}).json()
    no_note = owner.post(f"/api/v1/payment-applications/{a['id']}/submit", json={"version": a["version"]})
    assert no_note.status_code == 422 and no_note.json()["error"]["details"][0]["field"] == "retention_note"
    a = owner.patch(f"/api/v1/payment-applications/{a['id']}",
                    json={"version": a["version"], "retention_note": "Reduced by agreement (letter 14 Oct)"}).json()
    assert act(owner, a, "submit")["status"] == "submitted"


def test_milestone_validation_and_permissions(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid, pc = job["owner"], job["pid"], job["pc"]
    url = f"/api/v1/contracts/{pc['id']}/milestones"
    v = pc["version"]
    assert owner.put(url, json={"version": v, "practical_completion_date": (TODAY + timedelta(days=1)).isoformat()}).status_code == 422
    assert owner.put(url, json={"version": v, "practical_completion_date": (SIGNED - timedelta(days=1)).isoformat()}).status_code == 422
    bad = owner.put(url, json={"version": v, "practical_completion_date": TODAY.isoformat(),
                               "defects_end_date": (TODAY - timedelta(days=1)).isoformat()})
    assert bad.status_code == 422 and bad.json()["error"]["details"][0]["field"] == "defects_end_date"
    assert owner.put(url, json={"version": v, "defects_end_date": TODAY.isoformat()}).status_code == 422  # PC first
    assert owner.put(url, json={"version": v + 3, "practical_completion_date": TODAY.isoformat()}).status_code == 409
    pm = invite_and_join(owner, "project_manager")
    owner.post(f"/api/v1/projects/{pid}/members", json={"user_id": pm.user_id, "project_role": "project_manager"})
    assert pm.put(url, json={"version": v, "practical_completion_date": TODAY.isoformat()}).status_code == 403
    draft = owner.post(f"/api/v1/projects/{pid}/contracts", json={"title": "Draft", "contract_form": "lump_sum"}).json()
    r = owner.put(f"/api/v1/contracts/{draft['id']}/milestones",
                  json={"version": draft["version"], "practical_completion_date": TODAY.isoformat()})
    assert r.status_code == 409
    ok = owner.put(url, json={"version": v, "practical_completion_date": TODAY.isoformat(),
                              "defects_end_date": (TODAY + timedelta(days=365)).isoformat()})
    assert ok.status_code == 200 and ok.json()["defects_end_date"] == (TODAY + timedelta(days=365)).isoformat()
    log = owner.get(f"/api/v1/audit-events?entity_type=contract&entity_id={pc['id']}").json()["items"]
    assert log[0]["action"] == "contract.milestones_updated"


def test_register_includes_subcontract_retention(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid = job["owner"], job["pid"]
    v = owner.post("/api/v1/companies", json={"name": "Northside Electric", "company_type": "subcontractor"}).json()
    sc = owner.post(f"/api/v1/projects/{pid}/commitments", json={
        "commitment_type": "subcontract", "vendor_company_id": v["id"], "title": "Electrical",
        "contract_form": "aia_a401", "retention_percent": "5"}).json()
    sc = owner.post(f"/api/v1/commitments/{sc['id']}/lines", json={"description": "Electrical", "amount": "200000.00"}).json()
    sc = owner.post(f"/api/v1/commitments/{sc['id']}/execute",
                    json={"executed_date": SIGNED.isoformat(), "version": sc["version"]}).json()
    a = owner.post(f"/api/v1/projects/{pid}/payment-applications",
                   json={"commitment_id": sc["id"], "period_to": TODAY.isoformat()}).json()
    a = owner.put(f"/api/v1/payment-applications/{a['id']}/lines/{a['lines'][0]['id']}",
                  json={"this_period": "50000.00"}).json()
    act(owner, a, "submit")
    reg = owner.get(f"/api/v1/projects/{pid}/retention").json()
    row = next(r for r in reg if r["direction"] == "incoming")
    assert (row["counterparty"], row["held"], row["contract_rate"]) == ("Northside Electric", "2500.00", "5.00")
    assert row["next_release"] is None  # no completion recorded on the subcontract yet
