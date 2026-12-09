"""Native AcroForm PDF extraction and master-form verification using pypdf."""
from __future__ import annotations

import hashlib
import io
import json
import re
from typing import Any

from pypdf import PdfReader

ROW_DESC_RE = re.compile(r"^((?:req|doc)_\d+)_description$")
DOCUMENT_CLASSIFICATION = "Required Document"
DOCUMENT_RESPONSES = {
    "agreetoprovide": ("Agree to provide", "Complied"),
    "willnotagreetoprovide": ("Will not agree to provide", "Not Complied"),
}


def _normalized_description(value: Any) -> str:
    return (
        str(value or "").strip().replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
        .translate(str.maketrans({"−": "-", "≤": "<=", "≥": ">=", "μ": "µ"}))
    )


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
            parent = annot.get("/Parent")
            field = parent.get_object() if parent else annot
            fname = annot.get("/T") or field.get("/T")
            if not fname:
                continue
            fname = str(fname)
            if field.get("/FT") == "/Btn" and int(field.get("/Ff", 0)) & 32768:
                # A radio group has one value. Unselected widgets may also store /Off in /V.
                fval = _normalize_field_value(annot.get("/AS"))
                if fval == "/Off":
                    continue
            else:
                fval = _normalize_field_value(annot.get("/V"))
            if fname in seen_widgets and seen_widgets[fname] != fval and fval != "":
                raise ValueError(f"Conflicting repeated field values for '{fname}'")
            if fname not in seen_widgets or fval:
                seen_widgets[fname] = fval

    for k, v in seen_widgets.items():
        if k not in fields or (not fields[k] and v):
            fields[k] = v

    row_ids = sorted(
        {m.group(1) for k in fields if (m := ROW_DESC_RE.fullmatch(k))},
        key=lambda k: (k.startswith("doc_"), int(fields.get(f"{k}_serial") or k[4:])),
    )

    if not any(k.startswith("req_") for k in row_ids) or not fields.get("tender") or not fields.get("part"):
        raise ValueError("Unsupported or incomplete AcroForm; use TEC Form Generator PDF")

    meta = {k: fields.get(k, "") for k in ("tender", "part", "product", "qty", "revision")}
    if fields.get("document_reference"):
        meta["document_reference"] = fields["document_reference"]
    rows = []
    for req_id in row_ids:
        if req_id.startswith("doc_"):
            raw_response = fields.get(f"{req_id}_response", "")
            response_key = re.sub(r"[^a-z]", "", raw_response.lower())
            response, status = DOCUMENT_RESPONSES.get(
                response_key, ("" if raw_response in {"", "/Off"} else raw_response, "Review Required")
            )
            rows.append({
                "id": req_id,
                "description": fields.get(f"{req_id}_description", ""),
                "classification": DOCUMENT_CLASSIFICATION,
                "serial": fields.get(f"{req_id}_serial") or str(int(req_id[4:])),
                "raw": response,
                "status": status,
                "remarks": "",
            })
            continue
        raw_comp = fields.get(f"{req_id}_compliance", "")
        status = raw_comp if raw_comp in ("Complied", "Not Complied") else "Review Required"
        rows.append(
            {
                "id": req_id,
                "description": fields.get(f"{req_id}_description", ""),
                "parameter": fields.get(f"{req_id}_parameter", ""),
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
    for key in ("tender", "part", "product", "qty", "revision", "document_reference"):
        master_val = _normalized_description(details.get(key, ""))
        if master_val and meta.get(key, "").strip() != master_val:
            issues.append(f"Metadata mismatch for '{key}': PDF='{meta.get(key, '')}' vs Master='{master_val}'")

    master_rows = [
        r for r in master.get("rows", [])
        if isinstance(r, dict) and r.get("include", True) and r.get("required", True)
    ]
    master_documents = [d for d in master.get("documents", []) if isinstance(d, dict)]
    extracted_by_id = {r["id"]: r for r in extracted.get("rows", [])}
    total = len(master_rows) + len(master_documents)
    if total != len(extracted_by_id):
        issues.append(
            f"Requirement or document count mismatch: PDF has {len(extracted_by_id)}, Master has {total}"
        )

    for idx, mrow in enumerate(master_rows, 1):
        raw_id = str(mrow.get("id") or idx)
        rid = f"req_{int(raw_id):04d}" if raw_id.isdecimal() else raw_id
        erow = extracted_by_id.get(rid)
        if not erow:
            issues.append(f"Missing requirement '{rid}' in vendor PDF")
            continue
        m_parameter = _normalized_description(mrow.get("parameter"))
        m_desc = _normalized_description(mrow.get("description") or mrow.get("text"))
        if m_parameter and not mrow.get("description"):
            m_desc = f"{m_parameter}: {m_desc}"
        m_cls = str(mrow.get("classification") or "").strip()
        if m_desc and erow["description"].strip() != m_desc:
            issues.append(f"Requirement '{rid}' description altered or mismatched")
        if m_cls and erow["classification"].strip() != m_cls:
            issues.append(f"Requirement '{rid}' classification altered or mismatched")
        if m_parameter and erow.get("parameter") != m_parameter:
            issues.append(f"Requirement '{rid}' parameter altered or mismatched")

    for idx, document in enumerate(master_documents, 1):
        raw_id = str(document.get("id") or idx)
        rid = f"doc_{int(raw_id):04d}" if raw_id.isdecimal() else raw_id
        erow = extracted_by_id.get(rid)
        if not erow:
            issues.append(f"Missing required document '{rid}' in vendor PDF")
        elif erow["description"] != _normalized_description(document.get("name")):
            issues.append(f"Required document '{rid}' name altered or mismatched")

    return len(issues) == 0, issues
