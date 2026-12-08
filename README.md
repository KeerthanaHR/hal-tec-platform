# HAL TEC Unified Automation Platform (Stage I + Stage II)

Unified offline/LAN web platform combining:
- **Stage I — Form Control & Generator**: Create standardized native AcroForm PDFs, manage shared templates, and track immutable form versions (`TEC-YYYY-NNNNNN`) with SHA-256 checksums.
- **Stage II — Vendor Evaluation & Excel Export**: Upload vendor-filled PDFs, extract AcroForm fields (`pypdf`), verify against the stored Stage I master specification, review compliance/remarks, persist evaluation statements (`TEC-EVAL-YYYY-NNNNNN`), and export HAL-format `.xlsx` comparative statements (`openpyxl`).

## Run Locally
```bat
run_platform.bat
```
Or from PowerShell:
```powershell
.\.venv-local\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your browser.

## Import a Normal PDF as a Fillable Form
1. Sign in as **HOD Admin** or **Form Creator** and open **Create Form**.
2. Under **Import a normal PDF**, choose a text-based PDF and select **Extract & map PDF**.
3. Review the detected tender details and specification rows. Fields can be renamed, added, marked mandatory, or deleted; specification rows can also be added, excluded, or deleted.
4. Preview or download the generated fillable AcroForm PDF.

Image-only scanned PDFs are processed locally with OCR. In four-column specification tables, the source Vendor Compliance column is ignored. OCR output must be reviewed before issuing the generated form. The mapper supports documents up to 50 MB and 300 pages.

Digital table PDFs are mapped using page coordinates rather than flattened reading order. This preserves merged parameter groups, repeated section numbering, Essential/Desirable classifications, and multi-page continuation rows. Drawing-only and non-compliance annexure pages are reported as reference pages instead of being converted into vendor questions. All imported drafts must be reviewed before issue.

## Evaluation Decisions
The evaluation matrix highlights **Not Complied** responses and rows containing remarks. Any remark sets **Offer is technically** to **Review Required** until the evaluator reviews it and selects the final **Acceptable** or **Not Acceptable** decision. The selected decision is retained in saved statements and Excel exports. When the final decision is **Acceptable**, query/remark text is omitted from the final Excel workbook while remaining stored in the evaluation audit record.

## Vercel Hobby Prototype

Import the private demo repository on Vercel with the project root at the folder that contains `requirements.txt`. Use the default FastAPI settings. Set these environment variables before deployment.

| Variable | Value |
| --- | --- |
| `HAL_TEC_HOSTED` | `1` |
| `HAL_TEC_DATA_DIR` | `/tmp/hal-tec/data` |
| `HAL_TEC_BACKUP_DIR` | `/tmp/hal-tec/backups` |
| `HAL_TEC_ADMIN_EMAIL` | Email for the prototype administrator |
| `HAL_TEC_ADMIN_PASSWORD` | A new random password |
| `HAL_TEC_SECRET_KEY` | A separate random session signing secret |

Use synthetic specifications and vendor records. The function's temporary filesystem can reset between instances or deployments, and Hobby requests have a 4.5 MB body limit. Check `/api/health` after deployment and sign in at `/login`.

## Run Automated Tests
```powershell
.\.venv-local\Scripts\python.exe -m pytest -v
```
