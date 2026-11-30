"""One report model, three outputs (CSV, XLSX, PDF).

Rules:
* Figures come from the same services as the screens; nothing is recalculated here and nothing is converted to
  float. CSV writes plain decimal strings ("1234.50"), XLSX writes numbers with a 2-dp format, PDF formats the
  Decimal with digit grouping.
* Text cells are protected against spreadsheet formula injection (a leading = + - @ tab or CR is prefixed with ').
* Dates follow the organization's country in PDF and XLSX display; CSV uses ISO 8601 for machine reading.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

Kind = Literal["text", "money", "percent", "date", "int"]
Format = Literal["csv", "xlsx", "pdf"]
MEDIA_TYPES: dict[str, str] = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
_DANGEROUS = ("=", "+", "-", "@", "\t", "\r")


@dataclass
class Column:
    key: str
    title: str
    kind: Kind = "text"
    width: float = 1.0  # relative width in PDF / XLSX


@dataclass
class Section:
    title: str
    columns: list[Column]
    rows: list[dict[str, Any]]
    total: dict[str, Any] | None = None
    note: str | None = None


@dataclass
class Report:
    title: str
    organization: str
    country: str  # "US" | "GB"
    currency: str | None
    meta: list[tuple[str, str]] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    footnote: str | None = None
    generated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def safe_text(value: Any) -> str:
    s = "" if value is None else str(value)
    return f"'{s}" if s.startswith(_DANGEROUS) else s


def _q2(value: Any) -> Decimal:
    """Money and percentages are already exact Decimals; this only fixes the scale (sums can come back as 0)."""
    return Decimal(value).quantize(Decimal("0.01"))


def _fmt_date(d: date | None, country: str) -> str:
    if d is None:
        return ""
    return d.strftime("%d/%m/%Y") if country == "GB" else d.strftime("%m/%d/%Y")


def _display(value: Any, kind: Kind, country: str) -> str:
    if value is None or value == "":
        return "" if kind == "text" else "-"
    if kind == "money":
        return f"{_q2(value):,}"
    if kind == "percent":
        return f"{_q2(value)}%"
    if kind == "date":
        return _fmt_date(value, country)
    return str(value)


def _plain(value: Any, kind: Kind) -> str:
    if value is None:
        return ""
    if kind in ("money", "percent"):
        return format(_q2(value), "f")
    if kind == "date":
        return value.isoformat()
    if kind == "int":
        return str(value)
    return safe_text(value)


# --- CSV ---------------------------------------------------------------------------------------------------------
def to_csv(r: Report) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow([safe_text(r.title)])
    w.writerow(["Organization", safe_text(r.organization)])
    for k, v in r.meta:
        w.writerow([safe_text(k), safe_text(v)])
    if r.currency:
        w.writerow(["Currency", r.currency])
    w.writerow(["Generated (UTC)", r.generated_at.strftime("%Y-%m-%d %H:%M")])
    for s in r.sections:
        w.writerow([])
        w.writerow([safe_text(s.title)])
        w.writerow([safe_text(c.title) for c in s.columns])
        for row in s.rows:
            w.writerow([_plain(row.get(c.key), c.kind) for c in s.columns])
        if s.total:
            w.writerow([_plain(s.total.get(c.key), c.kind) for c in s.columns])
        if s.note:
            w.writerow([safe_text(s.note)])
    if r.footnote:
        w.writerow([])
        w.writerow([safe_text(r.footnote)])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel opens UTF-8 correctly


# --- XLSX --------------------------------------------------------------------------------------------------------
def _sheet_name(title: str, used: set[str]) -> str:
    base = "".join(ch for ch in title if ch not in '[]:*?/\\')[:31] or "Sheet"
    name, n = base, 2
    while name in used:
        suffix = f" ({n})"
        name = base[: 31 - len(suffix)] + suffix
        n += 1
    used.add(name)
    return name


def to_xlsx(r: Report) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    bold = Font(bold=True)
    head_fill = PatternFill("solid", fgColor="E8EDF5")
    top = Border(top=Side(style="thin"))
    date_fmt = "dd/mm/yyyy" if r.country == "GB" else "mm/dd/yyyy"
    for s in r.sections or [Section("Report", [], [])]:
        ws = wb.create_sheet(_sheet_name(s.title, used))
        ws.append([safe_text(r.title)])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([safe_text(s.title)])
        ws["A2"].font = bold
        meta = [("Organization", r.organization), *r.meta]
        if r.currency:
            meta.append(("Currency", r.currency))
        meta.append(("Generated (UTC)", r.generated_at.strftime("%Y-%m-%d %H:%M")))
        for k, v in meta:
            ws.append([safe_text(k), safe_text(v)])
        ws.append([])
        header_row = ws.max_row + 1
        ws.append([safe_text(c.title) for c in s.columns])
        for cell in ws[header_row]:
            cell.font = bold
            cell.fill = head_fill
            cell.alignment = Alignment(wrap_text=True, vertical="top")

        def put(row: dict[str, Any], is_total: bool = False, ws: Any = ws, s: Section = s) -> None:
            values: list[Any] = []
            for c in s.columns:
                v = row.get(c.key)
                if v is None:
                    values.append(None)
                elif c.kind in ("money", "percent"):
                    values.append(_q2(v))
                elif c.kind in ("date", "int"):
                    values.append(v)
                else:
                    values.append(safe_text(v))
            ws.append(values)
            for i, c in enumerate(s.columns, start=1):
                cell = ws.cell(row=ws.max_row, column=i)
                if c.kind == "money":
                    cell.number_format = "#,##0.00;-#,##0.00"
                elif c.kind == "percent":
                    cell.number_format = '0.00"%"'
                elif c.kind == "date":
                    cell.number_format = date_fmt
                if is_total:
                    cell.font = bold
                    cell.border = top

        for row in s.rows:
            put(row)
        if s.total:
            put(s.total, is_total=True)
        if s.note:
            ws.append([])
            ws.append([safe_text(s.note)])
        ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
        for i, c in enumerate(s.columns, start=1):
            longest = max([len(c.title)] + [len(_display(row.get(c.key), c.kind, r.country)) for row in s.rows[:500]])
            ws.column_dimensions[get_column_letter(i)].width = min(max(10, longest + 2), 60)
    if r.footnote and wb.worksheets:
        ws = wb.worksheets[-1]
        ws.append([])
        ws.append([safe_text(r.footnote)])
    out = io.BytesIO()
    wb.properties.creator = "QS Intelligence"
    wb.save(out)
    return out.getvalue()


# --- PDF ---------------------------------------------------------------------------------------------------------
_INK = colors.HexColor("#0F1B33")
_MUTED = colors.HexColor("#56627A")
_LINE = colors.HexColor("#D5DCE8")
_HEAD = colors.HexColor("#E8EDF5")


def _pdf_text(value: str) -> str:
    """Escape for ReportLab paragraphs and keep to characters the built-in fonts can draw."""
    s = value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for ch in (0x2212, 0x2013, 0x2014):  # minus, en dash, em dash
        s = s.replace(chr(ch), "-")
    s = s.replace(chr(0x2019), "'")
    return s


def to_pdf(r: Report) -> bytes:
    out = io.BytesIO()
    pagesize = landscape(A4 if r.country == "GB" else letter)
    doc = SimpleDocTemplate(
        out, pagesize=pagesize, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
        title=r.title, author=r.organization, creator="QS Intelligence",
    )
    title = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=_INK)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=_INK, spaceBefore=8)
    small = ParagraphStyle("s", fontName="Helvetica", fontSize=8, leading=10.5, textColor=_MUTED)
    cell = ParagraphStyle("c", fontName="Helvetica", fontSize=7.5, leading=9.2, textColor=_INK)
    cell_r = ParagraphStyle("cr", parent=cell, alignment=2)
    cell_b = ParagraphStyle("cb", parent=cell, fontName="Helvetica-Bold")
    cell_br = ParagraphStyle("cbr", parent=cell_b, alignment=2)

    story: list[Any] = [Paragraph(_pdf_text(r.title), title), Spacer(1, 3)]
    meta = [("Organization", r.organization), *r.meta]
    if r.currency:
        meta.append(("Amounts in", r.currency))
    story.append(Paragraph(" &nbsp;·&nbsp; ".join(f"<b>{_pdf_text(k)}</b> {_pdf_text(v)}" for k, v in meta), small))
    width = pagesize[0] - doc.leftMargin - doc.rightMargin
    for s in r.sections:
        story.append(Paragraph(_pdf_text(s.title), h2))
        story.append(Spacer(1, 3))
        if not s.rows:
            story.append(Paragraph("No records.", small))
            continue
        weights = [c.width for c in s.columns]
        col_w = [width * w / sum(weights) for w in weights]
        right = [c.kind in ("money", "percent", "int") for c in s.columns]
        pairs = list(zip(s.columns, right, strict=True))
        data = [[Paragraph(_pdf_text(c.title), cell_br if rt else cell_b) for c, rt in pairs]]
        for row in s.rows:
            data.append([
                Paragraph(_pdf_text(_display(row.get(c.key), c.kind, r.country)), cell_r if rt else cell)
                for c, rt in zip(s.columns, right, strict=True)
            ])
        if s.total:
            data.append([
                Paragraph(_pdf_text(_display(s.total.get(c.key), c.kind, r.country) if s.total.get(c.key) is not None
                                    else ""), cell_br if rt else cell_b)
                for c, rt in zip(s.columns, right, strict=True)
            ])
        t = Table(data, colWidths=col_w, repeatRows=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), _HEAD),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, _LINE),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        if s.total:
            style.append(("LINEABOVE", (0, -1), (-1, -1), 1, _INK))
        t.setStyle(TableStyle(style))
        story.append(t)
        if s.note:
            story.append(Spacer(1, 3))
            story.append(Paragraph(_pdf_text(s.note), small))
    if r.footnote:
        story.append(Spacer(1, 8))
        story.append(Paragraph(_pdf_text(r.footnote), small))
    stamp = f"{r.organization} · {r.title} · generated {r.generated_at:%Y-%m-%d %H:%M} UTC by QS Intelligence"

    def footer(canvas: Any, d: Any) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(_MUTED)
        canvas.drawString(d.leftMargin, 8 * mm, _pdf_text(stamp)[:180])
        canvas.drawRightString(pagesize[0] - d.rightMargin, 8 * mm, f"Page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()


def render(r: Report, fmt: Format) -> bytes:
    return {"csv": to_csv, "xlsx": to_xlsx, "pdf": to_pdf}[fmt](r)
