"""HAL-format Excel comparative statement generator using OpenPyXL."""
from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


def _safe_text(value: Any) -> str:
    """Sanitize cell text to prevent spreadsheet formula injection while preserving literal text."""
    text = str(value if value is not None else "")
    if text and text[0] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def generate_comparative_excel(
    meta: dict[str, str],
    rows: list[dict[str, Any]],
    vendors: list[dict[str, Any]],
) -> bytes:
    """Build the HAL Technical Evaluation Statement & Extraction Details workbook in memory."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Technical Evaluation"

    num_cols = max(7, 3 + len(vendors))
    thin = Side(style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def merge(row_idx: int, col_start: int, col_end: int, text: str) -> None:
        if col_start < col_end:
            ws.merge_cells(start_row=row_idx, start_column=col_start, end_row=row_idx, end_column=col_end)
        cell = ws.cell(row_idx, col_start, _safe_text(text))
        cell.data_type = "s"

    def write_line(row_idx: int, values: list[Any]) -> None:
        for col_idx, val in enumerate(values, 1):
            cell = ws.cell(row_idx, col_idx, _safe_text(val))
            cell.data_type = "s"

    tender_no = meta.get("tender", "")
    part_no = meta.get("part", "")

    merge(1, 1, num_cols, f"TECHNICAL EVALUATION STATEMENT AND RECOMMENDATION FOR ENQUIRY No. {tender_no}")
    merge(2, 1, 3, "AS PER RFQ: HAL TERMS AND CONDITIONS")
    merge(2, 4, num_cols, "VENDORS RESPONSE")
    write_line(3, ["MSR SL. No.", "PART NO.", "DESCRIPTION"] + [v.get("vendor", "") for v in vendors])

    r = 4
    for idx, row in enumerate(rows, 1):
        rid = row["id"]
        responses = []
        for vendor in vendors:
            entry = vendor["rows"].get(rid, {})
            value = str(entry.get("status", "Review Required"))
            if rid.startswith("doc_") and entry.get("raw"):
                value += f"\nVendor response: {entry['raw']}"
            remark = str(entry.get("remarks", "")).strip()
            if remark and vendor.get("decision") != "Acceptable":
                value += f"\nRemark: {remark}"
            responses.append(value)
        write_line(
            r,
            [idx, part_no, ("Required document: " if rid.startswith("doc_") else "") + row.get("label", rid)]
            + responses,
        )
        r += 1

    merge(r, 1, 3, "Offer is technically")
    for col_idx, v in enumerate(vendors, 4):
        cell = ws.cell(r, col_idx, _safe_text(v.get("decision", "Review Required")))
        cell.data_type = "s"
    r += 1

    merge(r, 1, 3, "TOTAL NO OF ITEMS QUOTED")
    merge(r, 4, num_cols, "Review Required (quotation not captured by form)")
    r += 1

    merge(r, 1, num_cols, "Note: This TEC covers technical parameters only; commercial points are not included.")
    r += 1
    merge(r, 1, num_cols, "TECHNICAL RECOMMENDATION:")
    r += 1

    recommendations = [
        ("RECEIVED OFFERS", str(len(vendors))),
        ("REGRETTED OFFERS", "NIL (not reported)"),
        ("REJECTED OFFERS", ", ".join(v["vendor"] for v in vendors if v.get("decision") == "Not Acceptable") or "NIL"),
        ("NOT QUOTED OFFERS", "Review Required"),
        ("Single Offer Cases", "Yes" if len(vendors) == 1 else "NIL"),
        ("ACCEPTED OFFERS", ", ".join(v["vendor"] for v in vendors if v.get("decision") == "Acceptable") or "NIL"),
        ("Review Required", ", ".join(v["vendor"] for v in vendors if v.get("decision") == "Review Required") or "NIL"),
        ("Confirmation whether the Supplier meets all RFQ specs?", "Subject to TEC verification"),
    ]
    for label, val in recommendations:
        merge(r, 1, num_cols, f"{label}: {val}")
        r += 1

    merge(r, 1, 3, "Signature")
    ws.row_dimensions[r].height = 45
    r += 1
    write_line(r, ["Designation", "", "", "User Dept.", "CM (Project Cell)", "DGM (Q)", "DGM(P&S)"])

    for row in ws.iter_rows(min_row=1, max_row=r, max_col=num_cols):
        for cell in row:
            cell.font = Font(name="Arial", size=10, bold=(cell.row <= 3 or cell.row >= 4 + len(rows)))
            cell.alignment = Alignment(
                wrap_text=True,
                vertical="center",
                horizontal="center" if (cell.row <= 3 or cell.column >= 4) else "left",
            )
            cell.border = border

    for row_offset, row_meta in enumerate(rows, start=4):
        rid = row_meta["id"]
        for vendor_offset, vendor in enumerate(vendors, start=4):
            entry = vendor["rows"].get(rid, {})
            status = entry.get("status", "Review Required")
            has_remark = bool(str(entry.get("remarks", "")).strip()) and vendor.get("decision") != "Acceptable"
            cell = ws.cell(row_offset, vendor_offset)
            if status == "Not Complied":
                cell.fill = PatternFill("solid", fgColor="FCE8E8")
                cell.font = Font(name="Arial", size=10, bold=True, color="B42318")
            if has_remark:
                cell.fill = PatternFill("solid", fgColor="FFF1D6")
                cell.font = Font(name="Arial", size=10, bold=True, color="9A5800")

    for col_idx in range(1, num_cols + 1):
        ws.column_dimensions[get_column_letter(col_idx)].width = (
            9 if col_idx == 1 else 20 if col_idx == 2 else 34 if col_idx == 3 else 24
        )
    for row_idx in range(1, r + 1):
        if row_idx != r - 1:
            is_document = 4 <= row_idx < 4 + len(rows) and rows[row_idx - 4]["id"].startswith("doc_")
            ws.row_dimensions[row_idx].height = 48 if is_document else 32

    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    details_ws = wb.create_sheet("Extraction details")
    details_ws.append(
        ["Source PDF", "Vendor", "Requirement", "Original response", "Reviewed response", "Remarks", "Full specification"]
    )
    for v in vendors:
        for row in rows:
            rid = row["id"]
            entry = v["rows"].get(rid, {})
            details_ws.append(
                [
                    _safe_text(v.get("file", "")),
                    _safe_text(v.get("vendor", "")),
                    _safe_text(rid),
                    _safe_text(entry.get("raw", "")),
                    _safe_text(entry.get("status", "")),
                    _safe_text(entry.get("remarks", "")) if v.get("decision") != "Acceptable" else "",
                    _safe_text(row.get("description", "")),
                ]
            )

    for row in details_ws.iter_rows():
        for cell in row:
            cell.data_type = "s"
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for idx, width in enumerate((30, 25, 18, 22, 22, 45, 65), 1):
        details_ws.column_dimensions[get_column_letter(idx)].width = width
    details_ws.freeze_panes = "A2"
    details_ws.auto_filter.ref = details_ws.dimensions

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
