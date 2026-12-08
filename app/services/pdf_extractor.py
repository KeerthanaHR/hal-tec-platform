"""Native AcroForm PDF extraction and master-form verification using pypdf."""
from __future__ import annotations

import hashlib
import io
import json
import re
from typing import Any

from pypdf import PdfReader

REQ_DESC_RE = re.compile(r"^(req_\d+)_description$")


def _normalize_field_value(raw_val: Any) -> str:
    if raw_val is None:
        return ""
    if isinstance(raw_val, list):
        return str(raw_val[0]).strip() if raw_val else ""
    return str(raw_val).strip()


def extract_acroform_pdf(data: bytes, filename: str) -> dict[str, Any]:
    """Extract tender metadata, vendor name, and requirement responses from an AcroForm PDF."""
    if not data or not data.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF file")

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"Corrupted or unreadable PDF: {exc}") from exc

    if reader.is_encrypted:
        raise ValueError("Password-protected or encrypted PDF is not supported")

    raw_fields = reader.get_fields()
    if not raw_fields:
        raise ValueError("No native AcroForm fields found (PDF may be flattened or scanned)")

    fields: dict[str, str] = {}
    for name, field_obj in raw_fields.items():
        val = field_obj.get("/V") if isinstance(field_obj, dict) else getattr(field_obj, "value", "")
        fields[name] = _normalize_field_value(val)

    # Also inspect page widget annotations to detect conflicting repeated values
    seen_widgets: dict[str, str] = {}
    for page in reader.pages:
        annots = page.get("/Annots") or []
        for annot_ref in annots:
            annot = annot_ref.get_object()
            if annot.get("/Subtype") != "/Widget":
                continue
            fname = annot.get("/T")
            if not fname:
                parent = annot.get("/Parent")
                if parent:
                    fname = parent.get_object().get("/T")
            if not fname:
                continue
            fname = str(fname)
            fval = _normalize_field_value(annot.get("/V"))
            if fname in seen_widgets and seen_widgets[fname] != fval and fval != "":
                raise ValueError(f"Conflicting repeated field values for '{fname}'")
            if fname not in seen_widgets or fval:
                seen_widgets[fname] = fval

    for k, v in seen_widgets.items():
        if k not in fields or (not fields[k] and v):
            fields[k] = v

    req_ids = sorted(
        {m.group(1) for k in fields if (m := REQ_DESC_RE.fullmatch(k))},
        key=lambda k: int(fields.get(f"{k}_serial") or k[4:]),
    )

    if not req_ids or not fields.get("tender") or not fields.get("part"):
        raise ValueError("Unsupported or incomplete AcroForm; use TEC Form Generator PDF")

    meta = {k: fields.get(k, "") for k in ("tender", "part", "product", "qty", "revision")}
    rows = []
    for req_id in req_ids:
        raw_comp = fields.get(f"{req_id}_compliance", "")
        status = raw_comp if raw_comp in ("Complied", "Not Complied") else "Review Required"
        rows.append(
            {
                "id": req_id,
                "description": fields.get(f"{req_id}_description", ""),
                "classification": fields.get(f"{req_id}_classification", ""),
                "serial": fields.get(f"{req_id}_serial", ""),
                "raw": raw_comp,
                "status": status,
                "remarks": fields.get(f"{req_id}_remarks", ""),
            }
        )

    return {
        "file": filename,
        "sha256": hashlib.sha256(data).hexdigest(),
        "meta": meta,
        "vendor": fields.get("vendor_name", ""),
        "rows": rows,
    }


def verify_against_master_form(extracted: dict[str, Any], form_data_json: str) -> tuple[bool, list[str]]:
    """Verify extracted vendor PDF metadata and requirement definitions against the stored Stage I form."""
    issues: list[str] = []
    try:
        master = json.loads(form_data_json)
    except json.JSONDecodeError:
        return False, ["Stored master form data is invalid JSON"]

    details = {
        str(x.get("id")): str(x.get("value") or "").strip()
        for x in master.get("detailFields", [])
        if isinstance(x, dict)
    }
    meta = extracted.get("meta", {})
    for key in ("tender", "part", "product", "qty"):
        master_val = details.get(key, "")
        if master_val and meta.get(key, "").strip() != master_val:
            issues.append(f"Metadata mismatch for '{key}': PDF='{meta.get(key, '')}' vs Master='{master_val}'")

    master_rows = [
        r for r in master.get("rows", []) if isinstance(r, dict) and r.get("include", True)
    ]
    extracted_by_id = {r["id"]: r for r in extracted.get("rows", [])}
    if len(master_rows) != len(extracted.get("rows", [])):
        issues.append(
            f"Requirement count mismatch: PDF has {len(extracted.get('rows', []))}, Master has {len(master_rows)}"
        )

    for idx, mrow in enumerate(master_rows, 1):
        rid = mrow.get("id") or f"req_{idx:04d}"
        erow = extracted_by_id.get(rid)
        if not erow:
            issues.append(f"Missing requirement '{rid}' in vendor PDF")
            continue
        m_desc = str(mrow.get("description") or "").strip()
        m_cls = str(mrow.get("classification") or "").strip()
        if m_desc and erow["description"].strip() != m_desc:
            issues.append(f"Requirement '{rid}' description altered or mismatched")
        if m_cls and erow["classification"].strip() != m_cls:
            issues.append(f"Requirement '{rid}' classification altered or mismatched")

    return len(issues) == 0, issues
