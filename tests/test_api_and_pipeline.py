"""End-to-end automated tests for HAL TEC Unified Platform with RBAC & HOD User Provisioning."""
from __future__ import annotations

import base64
import io
import json
import os
import tempfile
from pathlib import Path

import pytest
import pymupdf
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from pypdf import PdfReader

# Isolate test database and storage before importing app
_TMP_DIR = Path(tempfile.mkdtemp(prefix="hal_tec_rbac_test_"))
os.environ["HAL_TEC_DATA_DIR"] = str(_TMP_DIR / "data")
os.environ["HAL_TEC_BACKUP_DIR"] = str(_TMP_DIR / "backups")
os.environ["HAL_TEC_DATABASE_URL"] = f"sqlite:///{(_TMP_DIR / 'data' / 'test.db').as_posix()}"

from app.main import app  # noqa: E402
from app.services.compliance_engine import compute_vendor_decision, recompute_all_decisions  # noqa: E402
from app.services.excel_generator import generate_comparative_excel  # noqa: E402
from app.services.pdf_extractor import extract_acroform_pdf  # noqa: E402
from app.services.normal_pdf_importer import (  # noqa: E402
    _map_ocr_table_page,
    map_digital_table_matrices,
    map_extracted_text,
)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password, "remember": True})


def _demo_pdf(vendor: str = "") -> bytes:
    """Build a native AcroForm from the public dummy draft in the repository."""
    source = Path(__file__).parents[1] / "static" / "examples" / "sample-draft.json"
    draft = json.loads(source.read_text(encoding="utf-8"))
    fields = {key: draft[key] for key in ("tender", "part", "qty", "product")}
    labels = {"tender": "Tender No", "part": "Part No", "qty": "Quantity", "product": "Product"}
    lines = [f"{labels[key]}: {value}" for key, value in fields.items()]
    fields["vendor_name"] = vendor
    for number, row in enumerate(draft["rows"], 1):
        requirement = f"req_{number:04d}"
        fields[f"{requirement}_description"] = row["text"]
        fields[f"{requirement}_classification"] = row["classification"]
        fields[f"{requirement}_serial"] = str(number)
        fields[f"{requirement}_compliance"] = "Complied" if vendor else ""
        fields[f"{requirement}_remarks"] = ""
        lines.append(f"{number}. {row['text']} ({row['classification']})")

    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((36, 45), "\n".join(lines), fontsize=10)
        for index, (name, value) in enumerate(fields.items()):
            top = 270 + index * 17
            widget = pymupdf.Widget()
            widget.field_name = name
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_value = value
            widget.rect = pymupdf.Rect(36, top, 500, top + 15)
            page.add_widget(widget)
        return pdf.tobytes()


def test_unauthenticated_redirects_and_401(client: TestClient):
    assert client.get("/api/health").status_code == 200
    assert client.get("/login").status_code == 200

    # Unauthenticated HTML routes redirect to /login
    dash = client.get("/dashboard", follow_redirects=False)
    assert dash.status_code == 302
    assert dash.headers["location"] == "/login"

    # Unauthenticated API routes return 401
    assert client.get("/api/forms").status_code == 401
    assert client.get("/api/users").status_code == 401
    assert client.post("/api/evaluate/sample").status_code == 401

    # Static assets still return 200 (no 404s)
    assert client.get("/css/portal.css?v=11").status_code == 200
    assert client.get("/js/portal.js?v=12").status_code == 200
    assert client.get("/js/app.js?v=16").status_code == 200
    assert client.get("/img/hal-logo.jpg").status_code == 200


def test_hod_issues_ids_and_rbac_enforced_end_to_end(client: TestClient, monkeypatch):
    demo_samples = _TMP_DIR / "demo-vendor-pdfs"
    demo_samples.mkdir(exist_ok=True)
    for vendor in ("Demo Vendor A", "Demo Vendor B"):
        (demo_samples / f"{vendor}.pdf").write_bytes(_demo_pdf(vendor))
    monkeypatch.setattr("app.main.SAMPLES_DIR", demo_samples)
    # 1. HOD Admin logs in
    assert _login(client, "hod@hal.local", "admin123").status_code == 200
    me = client.get("/api/auth/me").json()
    assert me["role"] == "HOD Admin"

    # HOD issues a Form Creator ID and a TEC Evaluator ID
    r1 = client.post(
        "/api/users",
        json={
            "email": "creator2@hal.local",
            "fullName": "Asha Form Creator",
            "department": "Specs Cell",
            "role": "Form Creator",
            "password": "pass123",
        },
    )
    assert r1.status_code == 200
    creator_id = r1.json()["user"]["id"]

    r2 = client.post(
        "/api/users",
        json={
            "email": "eval2@hal.local",
            "fullName": "Vikram TEC Evaluator",
            "department": "TEC Cell",
            "role": "TEC Evaluator",
            "password": "pass456",
        },
    )
    assert r2.status_code == 200
    eval_user_id = r2.json()["user"]["id"]

    users = client.get("/api/users").json()
    assert len(users) >= 5

    # 2. Switch to Form Creator (Stage I Team)
    assert _login(client, "creator2@hal.local", "pass123").status_code == 200
    fg_res = client.get("/forms/new")
    assert fg_res.status_code == 200
    # /forms/new is now embedded inside the unified portal shell with sidebar + collapse toggle
    assert 'id="sidebarToggle"' in fg_res.text
    assert 'src="/js/app.js?v=' in fg_res.text
    assert 'src="/js/portal.js?v=' in fg_res.text

    # Form Creator CANNOT access Stage II evaluation or HOD user management or audit
    assert client.post("/api/evaluate/sample").status_code == 403
    assert client.get("/api/users").status_code == 403
    assert client.get("/api/audit").status_code == 403

    # Form Creator CAN create template & issue Stage I form
    tpl_res = client.post(
        "/api/templates",
        json={
            "name": "Digital Multimeter Template",
            "data": {
                "detailFields": [{"id": "tender", "value": "DEMO-001"}],
                "rows": [{"id": "req_0001", "description": "Display", "classification": "Essential", "include": True}],
            },
        },
    )
    assert tpl_res.status_code == 200

    fake_pdf = base64.b64encode(_demo_pdf()).decode("ascii")
    form_payload = {
        "status": "Issued",
        "changeNote": "Initial issued specification",
        "data": {
            "detailFields": [
                {"id": "tender", "value": "DEMO-001"},
                {"id": "part", "value": "DMM-01"},
                {"id": "product", "value": "Digital Multimeter"},
                {"id": "qty", "value": "02 (Two)"},
            ],
            "rows": [
                {"id": "req_0001", "description": "Display: Digital LCD display with clear reading indication.", "classification": "Essential", "include": True},
                {"id": "req_0002", "description": "Measurement: AC/DC voltage, resistance and continuity measurement capability.", "classification": "Essential", "include": True},
                {"id": "req_0003", "description": "Accessories: Supply test leads and an operating manual with each instrument.", "classification": "Essential", "include": True},
                {"id": "req_0004", "description": "Warranty: Minimum 12 months from acceptance.", "classification": "Essential", "include": True},
                {"id": "req_0005", "description": "Protective carrying case shall be provided.", "classification": "Desirable", "include": True},
            ],
        },
        "pdfBase64": fake_pdf,
    }
    f_res = client.post("/api/forms", json=form_payload)
    assert f_res.status_code == 200
    form_id = f_res.json()["id"]
    assert client.get(f"/api/forms/{form_id}/versions/1/pdf").status_code == 200

    # 3. Switch to TEC Evaluator (Stage II Team)
    assert _login(client, "eval2@hal.local", "pass456").status_code == 200

    # TEC Evaluator CANNOT create/issue forms, templates, or manage users
    assert client.post("/api/forms", json=form_payload).status_code == 403
    assert client.post("/api/templates", json={"name": "X", "data": {}}).status_code == 403
    assert client.get("/api/users").status_code == 403
    assert client.get("/api/audit").status_code == 403

    # TEC Evaluator CAN extract sample PDFs, verify against Stage I master form, save & export
    res = client.post("/api/evaluate/sample")
    assert res.status_code == 200
    data = res.json()
    assert data["errors"] == []
    assert len(data["vendors"]) == 2
    assert all(v["master_match"] is True for v in data["vendors"])

    v1 = next(v for v in data["vendors"] if v["vendor"] == "Demo Vendor A")
    v2 = next(v for v in data["vendors"] if v["vendor"] == "Demo Vendor B")
    rows_payload = [
        {"id": r["id"], "label": r["description"].split(":")[0], "description": r["description"], "classification": r["classification"], "serial": r["serial"]}
        for r in v1["rows"]
    ]
    vendors_payload = [
        {"file": v["file"], "vendor": v["vendor"], "decision": "Acceptable", "rows": {r["id"]: {"raw": r["raw"], "status": r["status"], "remarks": r["remarks"]} for r in v["rows"]}}
        for v in (v1, v2)
    ]

    save_res = client.post(
        "/api/evaluations",
        json={
            "formId": data["master"]["formId"],
            "formVersion": data["master"]["version"],
            "status": "Reviewed",
            "meta": v1["meta"],
            "rows": rows_payload,
            "vendors": vendors_payload,
        },
    )
    assert save_res.status_code == 200
    eval_id = save_res.json()["id"]

    vendors_payload[1]["rows"]["req_0001"]["remarks"] = "=CMD('calc')"
    vendors_payload[1]["decision"] = "Acceptable"
    update_res = client.post(
        "/api/evaluations",
        json={
            "evaluationId": eval_id,
            "formId": data["master"]["formId"],
            "formVersion": data["master"]["version"],
            "status": "Reviewed",
            "meta": v1["meta"],
            "rows": rows_payload,
            "vendors": vendors_payload,
        },
    )
    assert update_res.status_code == 200
    saved_again = client.get(f"/api/evaluations/{eval_id}").json()
    assert saved_again["vendors"][1]["decision"] == "Acceptable"
    exp_res = client.post("/api/evaluations/export", json={"evaluationId": eval_id, "meta": v1["meta"], "rows": rows_payload, "vendors": vendors_payload})
    assert exp_res.status_code == 200
    wb = load_workbook(io.BytesIO(exp_res.content))
    assert "Technical Evaluation" in wb.sheetnames
    assert "Extraction details" in wb.sheetnames
    assert wb["Extraction details"].max_row == 11
    assert wb["Technical Evaluation"]["E9"].value == "Acceptable"
    assert "Remark:" not in wb["Technical Evaluation"]["E4"].value
    assert wb["Extraction details"]["F7"].value in (None, "")
    assert client.get(f"/api/evaluations/{eval_id}/download").status_code == 200

    # 4. Switch back to HOD Admin: edit/disable/delete users, reopen/delete evaluation, delete form
    assert _login(client, "hod@hal.local", "admin123").status_code == 200
    assert client.patch(f"/api/users/{creator_id}", json={"fullName": "Asha Senior", "isActive": False}).status_code == 200
    assert _login(client, "creator2@hal.local", "pass123").status_code == 403

    assert _login(client, "hod@hal.local", "admin123").status_code == 200
    assert client.post(f"/api/users/{eval_user_id}/reset-password", json={"password": "newpass99"}).status_code == 200
    assert _login(client, "eval2@hal.local", "newpass99").status_code == 200
    assert client.post("/api/auth/change-password", json={"currentPassword": "newpass99", "newPassword": "evalpass77"}).status_code == 200
    prof_res = client.patch(
        "/api/auth/profile",
        json={
            "phone": "+91 98765 00001",
            "designation": "Senior TEC Member",
            "avatarData": "data:image/png;base64,iVBORw0KGgo=",
        },
    )
    assert prof_res.status_code == 200
    assert prof_res.json()["user"]["phone"] == "+91 98765 00001"
    assert prof_res.json()["user"]["designation"] == "Senior TEC Member"

    # HOD checks audit trail, record-level traceability, and CSV export
    assert _login(client, "hod@hal.local", "admin123").status_code == 200
    assert len(client.get(f"/api/audit/trace/form/{form_id}").json()) >= 2
    assert client.post(f"/api/evaluations/{eval_id}/reopen").status_code == 200
    assert client.delete(f"/api/evaluations/{eval_id}").status_code == 200
    assert client.delete(f"/api/forms/{form_id}").status_code == 200
    assert client.delete(f"/api/users/{creator_id}").status_code == 200

    audit_rows = client.get("/api/audit?entityType=form").json()
    assert any(a["actor_email"] == "creator2@hal.local" and a["actor_role"] == "Form Creator" for a in audit_rows)

    csv_res = client.get("/api/audit/export")
    assert csv_res.status_code == 200
    assert "Actor Email" in csv_res.text

    events = {e["event_type"] for e in client.get("/api/audit").json()}
    assert {"auth.login", "user.issued", "user.updated", "user.password_reset", "user.deleted", "form.created", "form.pdf_downloaded", "form.deleted", "evaluation.created", "evaluation.exported", "evaluation.deleted"}.issubset(events)


def test_compliance_rules_and_invalid_pdf_rejection():
    v_dup_a = {"vendor": "Acme", "rows": {"req_0001": {"status": "Complied"}}}
    v_dup_b = {"vendor": "acme", "rows": {"req_0001": {"status": "Complied"}}}
    v_rej = {"vendor": "Beta", "rows": {"req_0001": {"status": "Not Complied"}}}
    v_remark = {"vendor": "Gamma", "rows": {"req_0001": {"status": "Not Complied", "remarks": "Alternative is acceptable"}}}
    assert compute_vendor_decision(v_dup_a, [v_dup_a, v_dup_b]) == "Review Required"
    assert compute_vendor_decision(v_rej, [v_rej]) == "Not Acceptable"
    assert compute_vendor_decision(v_remark, [v_remark]) == "Review Required"
    v_remark["decision"] = "Acceptable"
    counts = recompute_all_decisions([v_remark])
    assert v_remark["decision"] == "Acceptable"
    assert counts["acceptable"] == 1

    with pytest.raises(ValueError, match="Invalid PDF"):
        extract_acroform_pdf(b"not-a-pdf", "bad.pdf")


def test_normal_pdf_text_mapping_and_secured_import(client: TestClient):
    mapped = map_extracted_text(
        """Tender / Enquiry No: RFQ-2026-17
Part number: HAL-42
Product description: Hydraulic Test Rig
Quantity: 2
Revision: C
1. The system shall operate at a minimum pressure of 250 bar.
2) Digital display is desirable for pressure indication.
3 - Calibration certificate must be supplied.
"""
    )
    values = {field["id"]: field["value"] for field in mapped["detailFields"]}
    assert values["tender"] == "RFQ-2026-17"
    assert values["part"] == "HAL-42"
    assert values["product"] == "Hydraulic Test Rig"
    assert values["qty"] == "2"
    assert any(field["label"] == "Revision" and field["value"] == "C" for field in mapped["detailFields"])
    assert len(mapped["rows"]) == 3
    assert mapped["rows"][1]["classification"] == "Desirable"

    assert client.post("/api/forms/import-pdf", files={"file": ("source.pdf", b"%PDF-invalid", "application/pdf")}).status_code == 401
    assert _login(client, "forms@hal.local", "forms123").status_code == 200
    response = client.post(
        "/api/forms/import-pdf",
        files={"file": ("Demo Specification.pdf", _demo_pdf(), "application/pdf")},
    )
    assert response.status_code == 200
    imported = response.json()
    imported_values = {field["id"]: field["value"] for field in imported["detailFields"]}
    assert imported_values == {
        "tender": "DEMO-001",
        "part": "DMM-01",
        "qty": "02 (Two)",
        "product": "Digital Multimeter",
    }
    assert len(imported["rows"]) == 5
    assert imported["rows"][-1]["classification"] == "Desirable"


def test_scanned_table_mapping_ignores_vendor_compliance_column():
    def item(text, xmin, xmax, ymin, ymax, score=0.99):
        return {
            "text": text,
            "score": score,
            "xmin": xmin,
            "xmax": xmax,
            "ymin": ymin,
            "ymax": ymax,
            "cx": (xmin + xmax) / 2,
            "cy": (ymin + ymax) / 2,
        }

    records = [
        item("SL No", 5, 40, 2, 18),
        item("Description", 100, 180, 2, 18),
        item("Essential/Desirable", 245, 300, 2, 18),
        item("Vendor Compliances", 320, 395, 2, 18),
        item("1", 10, 20, 48, 62),
        item("The equipment shall pass acceptance testing.", 50, 230, 46, 64),
        item("Essential", 250, 300, 48, 62),
        item("Not Complied", 325, 390, 45, 66),
    ]
    mapped = _map_ocr_table_page(records, 400, [0, 20, 40, 80])
    assert mapped is not None
    assert mapped["rows"] == [
        {
            "id": 1,
            "text": "The equipment shall pass acceptance testing",
            "classification": "Essential",
            "required": True,
        }
    ]


def test_layout_table_mapping_groups_parameters_and_ignores_vendor_answers():
    mapped = map_digital_table_matrices(
        [
            (
                1,
                [
                    ["Sl.no", "Parameter", "Description", "Essential/Desirable", "Vendor Compliance"],
                    ["1", "Product", "Static Frequency Converter", "Essential", "Complied"],
                    ["2", "INPUT", "AC Power Connection: 3 phase", "Essential", "Not Complied"],
                    ["", "", "Nominal voltage: 415V", "", "Vendor note must be ignored"],
                    ["", "", "Frequency: 50Hz", "", ""],
                    ["3", "Noise", "Maximum 75 dBA", "Desirable", "Complied"],
                ],
            )
        ]
    )
    assert mapped["layoutAware"] is True
    assert len(mapped["rows"]) == 3
    assert mapped["rows"][0]["text"] == "Product: Static Frequency Converter"
    assert "Nominal voltage: 415V" in mapped["rows"][1]["text"]
    assert "Frequency: 50Hz" in mapped["rows"][1]["text"]
    assert "Vendor note" not in mapped["rows"][1]["text"]
    assert mapped["rows"][2]["classification"] == "Desirable"


def test_layout_table_mapping_handles_sections_compliance_only_and_long_rows():
    long_text = " ".join(["acceptance requirement"] * 120)
    mapped = map_digital_table_matrices(
        [
            (
                12,
                [
                    ["", "Testing Procedure - Aircraft A", "Vendor Compliance"],
                    ["1", "Connect the brake unit to the test bench", ""],
                    ["2", long_text, "(Yes/No)"],
                ],
            ),
            (13, [["Component", "Description"], ["G1", "Pressure gauge drawing reference"]]),
        ]
    )
    assert mapped["referencePages"] == [13]
    assert mapped["rows"][0]["text"].startswith("Testing Procedure - Aircraft A:")
    assert any(row["text"].startswith("Continuation of requirement 2:") for row in mapped["rows"])
    assert all(len(row["text"]) <= 1500 for row in mapped["rows"])


def test_final_excel_hides_queries_only_for_acceptable_offers():
    rows = [{"id": "req_1", "label": "Pressure", "description": "Minimum pressure", "classification": "Essential", "serial": "1"}]
    vendors = [
        {
            "file": "accepted.pdf",
            "vendor": "Accepted Vendor",
            "decision": "Acceptable",
            "rows": {"req_1": {"status": "Not Complied", "remarks": "Deviation agreed"}},
        },
        {
            "file": "review.pdf",
            "vendor": "Review Vendor",
            "decision": "Review Required",
            "rows": {"req_1": {"status": "Not Complied", "remarks": "Clarification pending"}},
        },
    ]
    workbook = load_workbook(io.BytesIO(generate_comparative_excel({"tender": "T-1", "part": "P-1"}, rows, vendors)))
    summary = workbook["Technical Evaluation"]
    details = workbook["Extraction details"]
    assert "Remark:" not in summary["D4"].value
    assert "Remark: Clarification pending" in summary["E4"].value
    assert details["F2"].value in (None, "")
    assert details["F3"].value == "Clarification pending"


def test_reference_pages_survive_issue_and_preserve_vendor_fields(client: TestClient):
    from app.config import ROOT_DIR

    assert _login(client, "hod@hal.local", "admin123").status_code == 200
    with pymupdf.open() as drawing:
        for number in range(1, 4):
            drawing.new_page().insert_text((30, 45), f"Drawing sheet {number}")
        drawing_pdf = drawing.tobytes()

    files = {"file": ("drawing.pdf", drawing_pdf, "application/pdf")}
    assert client.post("/api/forms/references", files=files, data={"pages": "2-4"}).status_code == 400
    uploaded = client.post("/api/forms/references", files=files, data={"pages": "2-3"})
    assert uploaded.status_code == 200, uploaded.text
    reference = uploaded.json()
    assert reference["pageCount"] == 2

    logo = (ROOT_DIR / "static" / "img" / "hal-logo.jpg").read_bytes()
    image_upload = client.post(
        "/api/forms/references", files={"file": ("product.jpg", logo, "image/jpeg")}
    )
    assert image_upload.status_code == 200, image_upload.text
    photo = image_upload.json()
    assert photo["pageCount"] == 1

    attachments = [reference, photo]
    original = _demo_pdf("Demo Vendor B")
    combined = client.post(
        "/api/forms/with-references",
        files={"file": ("form.pdf", original, "application/pdf")},
        data={"referenceIds": [attachment["id"] for attachment in attachments]},
    )
    assert combined.status_code == 200, combined.text

    issued = client.post("/api/forms", json={
        "status": "Issued",
        "data": {"referenceAttachments": attachments},
        "pdfBase64": base64.b64encode(combined.content).decode(),
    })
    assert issued.status_code == 200, issued.text
    form_id = issued.json()["id"]
    assert client.get(f"/api/forms/{form_id}").json()["data"]["referenceAttachments"] == attachments
    stored = client.get(f"/api/forms/{form_id}/versions/1/pdf")
    assert stored.status_code == 200

    result = PdfReader(io.BytesIO(stored.content))
    assert len(result.pages) == len(PdfReader(io.BytesIO(original)).pages) + 3
    assert "Drawing sheet 2" in result.pages[-3].extract_text()
    assert "Drawing sheet 3" in result.pages[-2].extract_text()
    assert len(result.pages[-1].images) == 1
    before = extract_acroform_pdf(original, "original.pdf")
    after = extract_acroform_pdf(stored.content, "combined.pdf")
    assert (before["meta"], before["vendor"], before["rows"]) == (after["meta"], after["vendor"], after["rows"])

    assert _login(client, "tec@hal.local", "tec123").status_code == 200
    assert client.get(f"/api/forms/references/{reference['id']}").status_code == 403
