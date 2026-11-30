"""Exportable reports: CSV / XLSX / PDF carry exactly the figures the screens show."""

from __future__ import annotations

import base64
import csv
import io
import re
import zlib
from datetime import date, timedelta
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from tests.conftest import PASSWORD, Account, invite_and_join, make_project, register

TODAY = date.today()


def _pdf_text(data: bytes) -> str:
    """Best-effort text from ReportLab output (decompresses Flate streams) — enough to check figures."""
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1).strip()
        if raw.endswith(b"~>"):  # ReportLab default: ASCII85 then Flate
            raw = base64.a85decode(raw[:-2])
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        out.append(raw.decode("latin-1", "ignore"))
    return "".join(out)


@pytest.fixture
def job(owner):  # type: ignore[no-untyped-def]
    p = make_project(owner, number="26-900", name="Harbor Point")
    pid = p["id"]
    b = owner.post(f"/api/v1/projects/{pid}/budgets", json={"name": "Original budget"}).json()
    owner.post(f"/api/v1/budgets/{b['id']}/lines", json={"description": "All work", "amount": "800000.00"})
    owner.post(f"/api/v1/budgets/{b['id']}/approve")
    pc = owner.post(f"/api/v1/projects/{pid}/contracts", json={"title": "Prime", "contract_form": "lump_sum",
                                                               "retention_percent": "10"}).json()
    pc = owner.post(f"/api/v1/contracts/{pc['id']}/lines", json={"description": "Contract sum", "amount": "1000000.00"}).json()
    pc = owner.post(f"/api/v1/contracts/{pc['id']}/execute",
                    json={"executed_date": (TODAY - timedelta(days=30)).isoformat(), "version": pc["version"]}).json()
    co = owner.post("/api/v1/change-orders", json={"target_type": "contract", "target_id": pc["id"],
                                                   "title": "=HYPERLINK(\"http://x\")"}).json()
    co = owner.post(f"/api/v1/change-orders/{co['id']}/lines", json={"description": "Extra", "amount": "25000.00"}).json()
    co = owner.post(f"/api/v1/change-orders/{co['id']}/submit", json={"version": co["version"]}).json()
    owner.post(f"/api/v1/change-orders/{co['id']}/approve", json={"version": co["version"], "notes": "ok"})
    for desc, amt in (("Concrete", "200000.00"), ("Steel", "150000.00")):
        owner.post(f"/api/v1/projects/{pid}/cost-transactions",
                   json={"transaction_date": TODAY.isoformat(), "description": desc, "amount": amt})
    f = owner.post(f"/api/v1/projects/{pid}/forecasts", json={"period": TODAY.replace(day=1).isoformat()}).json()
    f = owner.post(f"/api/v1/forecasts/{f['id']}/approve", json={"version": f["version"]}).json()
    a = owner.post(f"/api/v1/projects/{pid}/payment-applications",
                   json={"contract_id": pc["id"], "period_to": TODAY.isoformat()}).json()
    a = owner.put(f"/api/v1/payment-applications/{a['id']}/lines/{a['lines'][0]['id']}",
                  json={"this_period": "315000.00"}).json()
    a = owner.post(f"/api/v1/payment-applications/{a['id']}/submit", json={"version": a["version"]}).json()
    return {"owner": owner, "pid": pid, "forecast": f, "app": a}


def get(acct: Account, path: str, fmt: str):  # type: ignore[no-untyped-def]
    return acct.get(f"/api/v1{path}", params={"format": fmt})


def rows_of(resp) -> list[list[str]]:  # type: ignore[no-untyped-def]
    return list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))


def test_cost_report_all_formats(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid = job["owner"], job["pid"]
    r = get(owner, f"/projects/{pid}/reports/cost-report", "csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert re.match(r'attachment; filename="26-900-cost-report-\d{4}-\d{2}-\d{2}\.csv"', r.headers["content-disposition"])
    assert r.headers["cache-control"] == "no-store"
    rows = rows_of(r)
    assert rows[0] == ["Cost report"] and ["Project", "26-900 Harbor Point"] in rows
    total = next(x for x in rows if len(x) > 1 and x[1] == "Total")
    # budget, approved changes, revised budget, committed, uncommitted, pending, cost to date
    assert total[2:] == ["800000.00", "0.00", "800000.00", "0.00", "800000.00", "0.00", "350000.00"]
    assert any(x[:2] == ["Forecast revenue", "1025000.00"] for x in rows)  # latest approved forecast section

    x = get(owner, f"/projects/{pid}/reports/cost-report", "xlsx")
    assert x.status_code == 200 and x.content[:2] == b"PK"
    wb = load_workbook(io.BytesIO(x.content))
    ws = wb.worksheets[0]
    values = [[c.value for c in row] for row in ws.iter_rows()]
    total_row = next(v for v in values if v[1] == "Total")
    assert Decimal(str(total_row[8])) == Decimal("350000")
    assert ws.cell(row=values.index(total_row) + 1, column=9).number_format == "#,##0.00;-#,##0.00"

    p = get(owner, f"/projects/{pid}/reports/cost-report", "pdf")
    assert p.status_code == 200 and p.content.startswith(b"%PDF") and b"%%EOF" in p.content[-64:]
    text = _pdf_text(p.content)
    assert "350,000.00" in text and "800,000.00" in text and "Page 1" in text


def test_payment_application_export_matches_screen(job) -> None:  # type: ignore[no-untyped-def]
    owner, a = job["owner"], job["app"]
    assert a["amount_due"] == "283500.00"  # 315,000 less 10% retention
    rows = rows_of(get(owner, f"/payment-applications/{a['id']}/export", "csv"))
    summary = {x[1]: x[2] for x in rows if len(x) == 3 and x[0].isdigit()}
    assert summary["Contract sum to date (1 + 2)"] == "1025000.00"
    assert summary["Retainage (10.00%)"] == "31500.00"
    assert summary["Current payment due (6 - 7)"] == "283500.00"
    sov_header = rows.index(["Item", "Description", "Scheduled value", "Previous", "This period", "Stored",
                             "Completed & stored", "%", "Balance", "Retainage"])
    assert rows[sov_header + 1][:5] == ["1", "Contract sum", "1000000.00", "0.00", "315000.00"]
    assert rows[sov_header + 1][7] == "31.50"
    pdf = get(owner, f"/payment-applications/{a['id']}/export", "pdf")
    assert pdf.headers["content-disposition"].endswith('pay-application-1.pdf"')
    assert "283,500.00" in _pdf_text(pdf.content) and "not an AIA document" in _pdf_text(pdf.content)
    wb = load_workbook(io.BytesIO(get(owner, f"/payment-applications/{a['id']}/export", "xlsx").content))
    assert [ws.title for ws in wb.worksheets] == ["Summary", "Schedule of values"]


def test_ledger_forecast_register_and_formula_injection(job) -> None:  # type: ignore[no-untyped-def]
    owner, pid, f = job["owner"], job["pid"], job["forecast"]
    ledger = rows_of(get(owner, f"/projects/{pid}/reports/cost-ledger", "csv"))
    assert [x[3] for x in ledger if len(x) > 3 and x[3] in ("Concrete", "Steel")] == ["Concrete", "Steel"]
    assert next(x for x in ledger if x and x[3:4] == ["Total"])[-1] == "350000.00"
    future = rows_of(owner.get(f"/api/v1/projects/{pid}/reports/cost-ledger",
                               params={"format": "csv", "date_to": (TODAY - timedelta(days=1)).isoformat()}))
    assert next(x for x in future if x and x[3:4] == ["Total"])[-1] == "0.00"

    fc = rows_of(get(owner, f"/forecasts/{f['id']}/export", "csv"))
    assert ["Forecast final cost", "800000.00"] in fc and ["Forecast gross profit", "225000.00"] in fc

    reg = get(owner, f"/projects/{pid}/reports/change-register", "csv")
    assert reg.headers["content-disposition"].count("change-order-register") == 1
    co_row = next(x for x in rows_of(reg) if x and x[0] == "CO-001")
    assert co_row[1].startswith("'=")  # a title starting with "=" cannot run as a spreadsheet formula
    assert co_row[-1] == "25000.00"
    ws = load_workbook(io.BytesIO(get(owner, f"/projects/{pid}/reports/change-register", "xlsx").content)).worksheets[0]
    assert any(c.value == "'=HYPERLINK(\"http://x\")" for row in ws.iter_rows() for c in row)


def test_portfolio_and_permissions(client, job) -> None:  # type: ignore[no-untyped-def]
    owner, pid = job["owner"], job["pid"]
    rows = rows_of(get(owner, "/reports/portfolio", "csv"))
    proj = next(x for x in rows if x and x[0] == "26-900")
    header = next(x for x in rows if x and x[0] == "No.")
    data = dict(zip(header, proj, strict=True))
    assert data["Revised contract"] == "1025000.00" and data["Cost to date"] == "350000.00"
    assert data["Forecast GP"] == "225000.00" and data["Billed to date"] == "315000.00"
    assert data["Over (+) / under (-) billed"] == "-133437.50"  # earned 448,437.50 (1,025,000 x 350/800)

    field = invite_and_join(owner, "field_engineer")
    assert get(field, "/reports/portfolio", "csv").status_code == 403  # no financial visibility
    assert get(field, f"/projects/{pid}/reports/cost-report", "csv").status_code in (403, 404)
    other = register(client, org="Rival GC")
    assert get(other, f"/projects/{pid}/reports/cost-report", "pdf").status_code == 404
    assert get(other, f"/payment-applications/{job['app']['id']}/export", "pdf").status_code == 404
    assert get(owner, f"/projects/{pid}/reports/cost-report", "docx").status_code == 422

    log = owner.get("/api/v1/audit-events?entity_type=tenant").json()["items"]
    assert any(e["summary"] == "Portfolio report exported (CSV)" for e in log)


def test_uk_register_and_dates(client) -> None:  # type: ignore[no-untyped-def]
    email = "uk-reports@example.com"
    body = client.post("/api/v1/auth/register", json={"full_name": "Alex QS", "email": email, "password": PASSWORD,
                                                      "organization_name": "Thames QS", "country_code": "GB"}).json()
    client.cookies.clear()
    uk = Account(client, email, body["session"]["user"]["id"], body["session"]["memberships"][0]["tenant_id"],
                 body["access_token"])
    p = make_project(uk, number="UK-1", delivery_method="traditional", contract_type="jct_sbc")
    uk.post(f"/api/v1/projects/{p['id']}/cost-transactions",
            json={"transaction_date": TODAY.isoformat(), "description": "Groundworks", "amount": "1000.00"})
    reg = get(uk, f"/projects/{p['id']}/reports/change-register", "csv")
    assert "variation-register" in reg.headers["content-disposition"] and rows_of(reg)[0] == ["Variation register"]
    ws = load_workbook(io.BytesIO(get(uk, f"/projects/{p['id']}/reports/cost-ledger", "xlsx").content)).worksheets[0]
    date_cell = next(c for row in ws.iter_rows() for c in row if isinstance(c.value, (date,)) and c.column == 1)
    assert date_cell.number_format == "dd/mm/yyyy"
    pdf = get(uk, f"/projects/{p['id']}/reports/cost-ledger", "pdf")
    assert TODAY.strftime("%d/%m/%Y") in _pdf_text(pdf.content) and "GBP" in _pdf_text(pdf.content)
