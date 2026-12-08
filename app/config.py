"""Configuration and paths for the unified HAL TEC Platform."""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import gettempdir

ROOT_DIR = Path(__file__).resolve().parent.parent
HOSTED_PROTOTYPE = os.environ.get("VERCEL") == "1" or os.environ.get("HAL_TEC_HOSTED") == "1"
STORAGE_ROOT = Path(gettempdir()) / "hal-tec" if HOSTED_PROTOTYPE else ROOT_DIR
DATA_DIR = Path(os.environ.get("HAL_TEC_DATA_DIR", STORAGE_ROOT / "data"))
BACKUP_DIR = Path(os.environ.get("HAL_TEC_BACKUP_DIR", STORAGE_ROOT / "backups"))
DOCUMENTS_DIR = DATA_DIR / "documents"
SUBMISSIONS_DIR = DATA_DIR / "submissions"
EXPORTS_DIR = DATA_DIR / "exports"
SAMPLES_DIR = ROOT_DIR / "samples"
TEMPLATES_DIR = ROOT_DIR / "templates"
STATIC_DIR = ROOT_DIR / "static"

DB_PATH = DATA_DIR / "tec_platform.db"
DATABASE_URL = os.environ.get("HAL_TEC_DATABASE_URL", f"sqlite:///{DB_PATH.as_posix()}")

ALLOWED_FORM_STATUSES = {
    "Draft",
    "Under Review",
    "Changes Requested",
    "Approved",
    "Issued",
    "Archived",
}
ALLOWED_EVALUATION_STATUSES = {"Draft", "Reviewed", "Finalized"}
ALLOWED_COMPLIANCE_CHOICES = {"Complied", "Not Complied", "Review Required"}

ROLE_HOD = "HOD Admin"
ROLE_FORM_CREATOR = "Form Creator"
ROLE_TEC_EVALUATOR = "TEC Evaluator"
ALLOWED_ROLES = {ROLE_HOD, ROLE_FORM_CREATOR, ROLE_TEC_EVALUATOR}

MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
