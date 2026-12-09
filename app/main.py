"""Unified FastAPI application for HAL TEC Stage I (Form Control) & Stage II (Evaluation)."""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form as FastAPIForm, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import (
    ALLOWED_EVALUATION_STATUSES,
    ALLOWED_FORM_STATUSES,
    ALLOWED_ROLES,
    DATA_DIR,
    DATABASE_URL,
    DOCUMENTS_DIR,
    EXPORTS_DIR,
    HOSTED_PROTOTYPE,
    MAX_UPLOAD_BYTES,
    ROLE_FORM_CREATOR,
    ROLE_HOD,
    ROLE_TEC_EVALUATOR,
    ROOT_DIR,
    SAMPLES_DIR,
    STATIC_DIR,
    SUBMISSIONS_DIR,
    TEMPLATES_DIR,
)
from app.database import SessionLocal, backup_sqlite_database, get_db, init_db
from app.models import (
    AuditEvent,
    Evaluation,
    Form,
    FormReference,
    FormVersion,
    Submission,
    Template,
    User,
    VendorResponse,
    utc_now_iso,
)
from app.schemas import (
    EvaluationSaveRequest,
    ExportRequest,
    FormSaveRequest,
    LoginRequest,
    PasswordResetRequest,
    ProfileUpdateRequest,
    SelfPasswordChangeRequest,
    TemplateCreate,
    UserCreateRequest,
    UserUpdateRequest,
)
from app.security import (
    SESSION_COOKIE_NAME,
    create_session_token,
    hash_password,
    verify_password,
    verify_session_token,
)
from app.services.compliance_engine import recompute_all_decisions
from app.services.excel_generator import generate_comparative_excel
from app.services.form_references import (
    MAX_REFERENCE_PAGES,
    append_references,
    prepare_reference,
)
from app.services.pdf_extractor import extract_acroform_pdf, verify_against_master_form
from app.services.normal_pdf_importer import import_normal_pdf


def _seed_default_users() -> None:
    with SessionLocal() as db:
        if db.scalar(select(func.count(User.id))) == 0:
            now = utc_now_iso()
            defaults = [
                ("hod@hal.local", "HOD Administrator", "Overhaul Division", ROLE_HOD, "admin123", "System"),
                ("forms@hal.local", "Specification Lead", "Design & Specs Cell", ROLE_FORM_CREATOR, "forms123", "hod@hal.local"),
                ("tec@hal.local", "TEC Committee Lead", "TEC Evaluation Cell", ROLE_TEC_EVALUATOR, "tec123", "hod@hal.local"),
            ]
            if HOSTED_PROTOTYPE:
                email = os.environ.get("HAL_TEC_ADMIN_EMAIL", "").strip().lower()
                password = os.environ.get("HAL_TEC_ADMIN_PASSWORD", "")
                if not email or not password:
                    raise RuntimeError("Set HAL_TEC_ADMIN_EMAIL and HAL_TEC_ADMIN_PASSWORD for the hosted prototype")
                defaults = [(email, "Demo Administrator", "Demo", ROLE_HOD, password, "System")]
            for email, name, dept, role, pwd, issuer in defaults:
                db.add(
                    User(
                        id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"hal-tec:demo:{email}") if HOSTED_PROTOTYPE else uuid.uuid4()),
                        email=email,
                        full_name=name,
                        department=dept,
                        role=role,
                        password_hash=hash_password(pwd),
                        is_active=True,
                        issued_by=issuer,
                        created_at=now,
                    )
                )
            db.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    _seed_default_users()
    backup_sqlite_database()
    yield


app = FastAPI(title="HAL TEC Unified Platform", version="2.0.0", lifespan=lifespan)

app.mount("/css", StaticFiles(directory=STATIC_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=STATIC_DIR / "js"), name="js")
app.mount("/img", StaticFiles(directory=STATIC_DIR / "img"), name="img")
app.mount("/examples", StaticFiles(directory=STATIC_DIR / "examples"), name="examples")


def _audit(
    db: Session,
    event_type: str,
    entity_type: str,
    entity_id: str,
    detail: str,
    actor: User | str = "Local Administrator",
    request: Request | None = None,
) -> None:
    if isinstance(actor, User):
        actor_name = actor.full_name[:100]
        actor_email = actor.email[:120]
        actor_role = actor.role[:40]
    else:
        actor_name = str(actor)[:100]
        actor_email = ""
        actor_role = ""
    ip_addr = request.client.host if (request and request.client) else ""
    db.add(
        AuditEvent(
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            actor=actor_name,
            actor_email=actor_email,
            actor_role=actor_role,
            ip_address=ip_addr[:64],
            detail=detail,
            created_at=utc_now_iso(),
        )
    )


def _safe_filename(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value).strip("_") or "document"


def _store_data_path(path: Path) -> str:
    try:
        return path.relative_to(DATA_DIR).as_posix()
    except ValueError:
        return str(path)


def _resolve_data_path(stored: str) -> Path:
    p = Path(stored)
    if p.is_absolute():
        return p
    candidate = DATA_DIR / p
    if candidate.is_file():
        return candidate
    return ROOT_DIR / p


def _form_to_dict(f: Form) -> dict[str, Any]:
    return {
        "id": f.id,
        "form_number": f.form_number,
        "title": f.title,
        "tender": f.tender,
        "part": f.part,
        "product": f.product,
        "status": f.status,
        "latest_version": f.latest_version,
        "created_by": f.created_by,
        "updated_by": f.updated_by or f.created_by,
        "created_at": f.created_at,
        "updated_at": f.updated_at,
        "archived": int(f.archived),
    }


def _version_to_dict(v: FormVersion) -> dict[str, Any]:
    return {
        "id": v.id,
        "form_id": v.form_id,
        "version": v.version,
        "status": v.status,
        "change_note": v.change_note,
        "pdf_path": v.pdf_path,
        "pdf_sha256": v.pdf_sha256,
        "created_by": v.created_by,
        "created_at": v.created_at,
    }


def _initials(name: str) -> str:
    parts = [p[0].upper() for p in name.split() if p]
    return "".join(parts[:2]) or "HT"


def _user_profile(u: User) -> dict[str, Any]:
    return {
        "id": u.id,
        "email": u.email,
        "name": u.full_name,
        "department": u.department,
        "phone": u.phone,
        "designation": u.designation,
        "avatarData": u.avatar_data,
        "role": u.role,
        "initials": _initials(u.full_name),
        "isActive": u.is_active,
        "issuedBy": u.issued_by,
        "createdAt": u.created_at,
    }


def _resolve_session_user(request: Request, db: Session) -> User | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    payload = verify_session_token(token)
    if not payload:
        return None
    user = db.get(User, payload["id"])
    if not user or not user.is_active:
        return None
    return user


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = _resolve_session_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")
    return user


def require_roles(*allowed_roles: str):
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Access denied for role '{user.role}'. Required: {', '.join(allowed_roles)}.",
            )
        return user

    return _dep


@app.post("/api/auth/login")
def login_user(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled. Contact HOD Admin.")

    profile = _user_profile(user)
    token = create_session_token({"id": user.id, "email": user.email, "role": user.role})
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=HOSTED_PROTOTYPE,
        samesite="lax",
        max_age=86400 * 7 if payload.remember else None,
    )
    _audit(db, "auth.login", "user", user.id, f"{user.email} signed in ({user.role})", user)
    db.commit()
    return {"ok": True, "user": profile}


@app.post("/api/auth/logout")
def logout_user(request: Request, response: Response, db: Session = Depends(get_db)):
    user = _resolve_session_user(request, db)
    if user:
        _audit(db, "auth.logout", "user", user.id, f"{user.email} signed out", user, request)
        db.commit()
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"ok": True}


@app.get("/api/auth/me")
def current_user(user: User = Depends(get_current_user)):
    return _user_profile(user)


# ---------------------------------------------------------------------------
# HOD User Provisioning & RBAC Management
# ---------------------------------------------------------------------------
@app.get("/api/users")
def list_users(
    _admin: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(User).order_by(User.created_at.desc())).all()
    return [_user_profile(u) for u in rows]


@app.post("/api/users")
def issue_user_id(
    payload: UserCreateRequest,
    admin: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    if payload.role not in ALLOWED_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed: {', '.join(sorted(ALLOWED_ROLES))}")
    email = payload.email.strip().lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(status_code=409, detail="A user ID with this email already exists")

    uid = str(uuid.uuid4())
    user = User(
        id=uid,
        email=email,
        full_name=payload.fullName.strip(),
        department=payload.department.strip() or "Overhaul Division",
        role=payload.role,
        password_hash=hash_password(payload.password),
        is_active=True,
        issued_by=admin.email,
        created_at=utc_now_iso(),
    )
    db.add(user)
    _audit(db, "user.issued", "user", uid, f"Issued {email} as {payload.role}", admin)
    db.commit()
    return {"ok": True, "user": _user_profile(user)}


@app.patch("/api/users/{user_id}")
def update_user_account(
    user_id: str,
    payload: UserUpdateRequest,
    admin: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == admin.id and payload.isActive is False:
        raise HTTPException(status_code=400, detail="HOD Admin cannot disable their own active account")
    if payload.fullName is not None:
        target.full_name = payload.fullName.strip() or target.full_name
    if payload.role is not None:
        if payload.role not in ALLOWED_ROLES:
            raise HTTPException(status_code=400, detail="Invalid role")
        target.role = payload.role
    if payload.isActive is not None:
        target.is_active = payload.isActive
    if payload.department is not None:
        target.department = payload.department.strip() or target.department

    _audit(
        db,
        "user.updated",
        "user",
        target.id,
        f"Updated {target.email}: role={target.role}, active={target.is_active}",
        admin,
    )
    db.commit()
    return {"ok": True, "user": _user_profile(target)}


@app.post("/api/users/{user_id}/reset-password")
def reset_user_password(
    user_id: str,
    payload: PasswordResetRequest,
    admin: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    target.password_hash = hash_password(payload.password)
    _audit(db, "user.password_reset", "user", target.id, f"Password reset for {target.email}", admin)
    db.commit()
    return {"ok": True}


@app.delete("/api/users/{user_id}")
def delete_user_account(
    user_id: str,
    admin: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == admin.id:
        raise HTTPException(status_code=400, detail="HOD Admin cannot delete their own account")
    email = target.email
    db.delete(target)
    _audit(db, "user.deleted", "user", user_id, f"Deleted user account {email}", admin)
    db.commit()
    return {"ok": True}


@app.post("/api/auth/change-password")
def change_own_password(
    payload: SelfPasswordChangeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.currentPassword, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.password_hash = hash_password(payload.newPassword)
    _audit(db, "auth.password_changed", "user", user.id, f"{user.email} changed their password", user)
    db.commit()
    return {"ok": True}


@app.patch("/api/auth/profile")
def update_own_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.fullName is not None:
        user.full_name = payload.fullName.strip() or user.full_name
    if payload.department is not None:
        user.department = payload.department.strip() or user.department
    if payload.phone is not None:
        user.phone = payload.phone.strip()[:40]
    if payload.designation is not None:
        user.designation = payload.designation.strip()[:80]
    if payload.avatarData is not None:
        if payload.avatarData and not payload.avatarData.startswith("data:image/"):
            raise HTTPException(status_code=400, detail="Avatar must be a valid image data URL")
        user.avatar_data = payload.avatarData
    _audit(db, "auth.profile_updated", "user", user.id, f"{user.email} updated profile settings", user)
    db.commit()
    return {"ok": True, "user": _user_profile(user)}


# ---------------------------------------------------------------------------
# Health & Dashboard Stats
# ---------------------------------------------------------------------------
@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(STATIC_DIR / "img" / "hal-logo.jpg", media_type="image/jpeg")


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "database": "sqlite" if DATABASE_URL.startswith("sqlite") else "postgresql",
        "serverTime": utc_now_iso(),
    }


@app.get("/api/stats")
def stats(_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    total_forms = db.scalar(select(func.count(Form.id))) or 0
    status_rows = db.execute(select(Form.status, func.count(Form.id)).group_by(Form.status)).all()
    statuses = {s: c for s, c in status_rows}
    template_count = db.scalar(select(func.count(Template.id))) or 0
    eval_count = db.scalar(select(func.count(Evaluation.id))) or 0
    recent = db.scalars(select(Form).order_by(Form.updated_at.desc()).limit(6)).all()
    recent_evals = db.scalars(select(Evaluation).order_by(Evaluation.updated_at.desc()).limit(5)).all()
    return {
        "totalForms": total_forms,
        "statuses": statuses,
        "templates": template_count,
        "evaluations": eval_count,
        "recent": [_form_to_dict(f) for f in recent],
        "recentEvaluations": [
            {
                "id": e.id,
                "statement_number": e.statement_number,
                "tender": e.tender,
                "part": e.part,
                "product": e.product,
                "status": e.status,
                "master_verified": e.master_verified,
                "updated_at": e.updated_at,
            }
            for e in recent_evals
        ],
    }


# ---------------------------------------------------------------------------
# Stage I: Templates & Controlled Forms
# ---------------------------------------------------------------------------
@app.post("/api/forms/import-pdf")
async def import_regular_pdf(
    file: UploadFile = File(...),
    user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    """Map source specification and document definitions into an editable Stage I draft."""
    name = file.filename or "source.pdf"
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the 50 MB upload limit")
    try:
        result = import_normal_pdf(data, name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit(
        db,
        "form.source_pdf_imported",
        "form",
        "draft",
        f"Mapped {name}: {len(result['detailFields'])} detail fields, "
        f"{len(result['rows'])} requirements and {len(result['documents'])} required documents",
        user,
    )
    db.commit()
    return result


@app.post("/api/forms/references")
async def upload_form_reference(
    file: UploadFile = File(...),
    pages: str = FastAPIForm(default="", max_length=200),
    _user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Reference files must be 50 MB or smaller")
    try:
        pdf, page_count = prepare_reference(data, pages)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    name = (file.filename or "Reference").replace("\\", "/").rsplit("/", 1)[-1][:200]
    reference = FormReference(
        id=str(uuid.uuid4()), name=name, page_count=page_count, byte_size=len(pdf), pdf=pdf
    )
    db.add(reference)
    db.commit()
    return {"id": reference.id, "name": reference.name, "pageCount": page_count}


@app.get("/api/forms/references/{reference_id}")
def view_form_reference(
    reference_id: uuid.UUID,
    _user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    reference = db.get(FormReference, str(reference_id))
    if reference is None:
        raise HTTPException(status_code=404, detail="Reference file not found")
    return Response(reference.pdf, media_type="application/pdf", headers={"Cache-Control": "private, no-store"})


@app.post("/api/forms/with-references")
def add_references_to_form_pdf(
    file: UploadFile = File(...),
    referenceIds: list[uuid.UUID] = FastAPIForm(..., min_length=1, max_length=MAX_REFERENCE_PAGES),
    _user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    form_pdf = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(form_pdf) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The fillable PDF exceeds the 50 MB limit")
    references = []
    for reference_id in dict.fromkeys(referenceIds):
        reference = db.get(FormReference, str(reference_id))
        if reference is None:
            raise HTTPException(status_code=404, detail="A reference file could not be found")
        references.append(reference)
    if sum(reference.page_count for reference in references) > MAX_REFERENCE_PAGES:
        raise HTTPException(status_code=400, detail=f"Use up to {MAX_REFERENCE_PAGES} reference pages per form")
    if len(form_pdf) + sum(reference.byte_size for reference in references) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="The combined PDF exceeds 50 MB. Remove some reference pages.")
    try:
        combined = append_references(form_pdf, ((reference.name, reference.pdf) for reference in references))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(combined, media_type="application/pdf")


@app.get("/api/templates")
def list_templates(_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Template).order_by(Template.name.asc())).all()
    return [
        {
            "id": t.id,
            "name": t.name,
            "updatedAt": t.updated_at,
            "data": json.loads(t.data_json),
        }
        for t in rows
    ]


@app.post("/api/templates")
def save_template(
    payload: TemplateCreate,
    user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    tid = payload.id or str(uuid.uuid4())
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Template name is required")
    updated = payload.updatedAt or utc_now_iso()
    encoded = json.dumps(payload.data, ensure_ascii=False, separators=(",", ":"))

    existing = db.get(Template, tid)
    try:
        if existing:
            existing.name = name
            existing.updated_at = updated
            existing.data_json = encoded
            _audit(db, "template.updated", "template", tid, name, user)
        else:
            db.add(Template(id=tid, name=name, updated_at=updated, data_json=encoded))
            _audit(db, "template.created", "template", tid, name, user)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A template with this name already exists") from exc

    return {"ok": True, "id": tid}


@app.delete("/api/templates/{template_id}")
def delete_template(
    template_id: str,
    user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    tpl = db.get(Template, template_id)
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found")
    name = tpl.name
    db.delete(tpl)
    _audit(db, "template.deleted", "template", template_id, name, user)
    db.commit()
    return {"ok": True}


@app.get("/api/forms")
def list_forms(q: str = "", status: str = "", _user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = select(Form)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Form.form_number.ilike(like),
                Form.title.ilike(like),
                Form.tender.ilike(like),
                Form.part.ilike(like),
                Form.product.ilike(like),
            )
        )
    if status.strip():
        stmt = stmt.where(Form.status == status.strip())
    rows = db.scalars(stmt.order_by(Form.updated_at.desc()).limit(200)).all()
    return [_form_to_dict(f) for f in rows]


@app.get("/api/forms/{form_id}")
def get_form(form_id: str, _user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    form = db.get(Form, form_id)
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    versions = db.scalars(
        select(FormVersion).where(FormVersion.form_id == form_id).order_by(FormVersion.version.desc())
    ).all()
    latest_data = json.loads(versions[0].data_json) if versions else {}
    return {
        "form": _form_to_dict(form),
        "versions": [_version_to_dict(v) for v in versions],
        "data": latest_data,
    }


@app.post("/api/forms")
def save_form(
    payload: FormSaveRequest,
    user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    if payload.status not in ALLOWED_FORM_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid form status")

    pdf_bytes: bytes | None = None
    if payload.pdfBase64:
        try:
            pdf_bytes = base64.b64decode(payload.pdfBase64, validate=True)
            if not pdf_bytes.startswith(b"%PDF-") or len(pdf_bytes) > MAX_UPLOAD_BYTES:
                raise ValueError
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid PDF document") from exc

    if payload.status == "Issued" and not pdf_bytes:
        raise HTTPException(
            status_code=400,
            detail="Issued status requires a generated PDF. Use Issue & store PDF in the form generator.",
        )

    details = {
        str(x.get("id")): str(x.get("value") or "")
        for x in payload.data.get("detailFields", [])
        if isinstance(x, dict)
    }
    tender = details.get("tender", "")[:100]
    part = details.get("part", "")[:100]
    product = details.get("product", "")[:200]
    title = (product or tender or "Technical Specification")[:180]
    now = utc_now_iso()
    form_id = payload.formId or str(uuid.uuid4())
    actor = user.full_name[:100]
    note = payload.changeNote[:500]

    existing = db.get(Form, form_id)
    if existing:
        if existing.status in {"Approved", "Issued", "Archived"} and payload.status == "Draft":
            raise HTTPException(
                status_code=400,
                detail="Approved, issued or archived forms cannot be overwritten as drafts",
            )
        version = existing.latest_version + 1
        number = existing.form_number
        existing.title = title
        existing.tender = tender
        existing.part = part
        existing.product = product
        existing.status = payload.status
        existing.latest_version = version
        existing.updated_by = actor
        existing.updated_at = now
        existing.archived = payload.status == "Archived"
        event = "form.version_created"
    else:
        year_prefix = f"TEC-{datetime.now().year}-"
        max_seq = 0
        for num in db.scalars(select(Form.form_number).where(Form.form_number.like(f"{year_prefix}%"))).all():
            try:
                max_seq = max(max_seq, int(num.split("-")[-1]))
            except ValueError:
                pass
        number = f"{year_prefix}{max_seq + 1:06d}"
        version = 1
        db.add(
            Form(
                id=form_id,
                form_number=number,
                title=title,
                tender=tender,
                part=part,
                product=product,
                status=payload.status,
                latest_version=version,
                created_by=actor,
                updated_by=actor,
                created_at=now,
                updated_at=now,
                archived=(payload.status == "Archived"),
            )
        )
        event = "form.created"

    pdf_rel_path: str | None = None
    pdf_sha256: str | None = None
    if pdf_bytes:
        folder = DOCUMENTS_DIR / form_id
        folder.mkdir(parents=True, exist_ok=True)
        file_path = folder / f"version_{version}.pdf"
        file_path.write_bytes(pdf_bytes)
        pdf_rel_path = _store_data_path(file_path)
        pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()

    db.add(
        FormVersion(
            form_id=form_id,
            version=version,
            status=payload.status,
            data_json=json.dumps(payload.data, ensure_ascii=False, separators=(",", ":")),
            change_note=note,
            pdf_path=pdf_rel_path,
            pdf_sha256=pdf_sha256,
            created_by=actor,
            created_at=now,
        )
    )
    _audit(db, event, "form", form_id, f"{number} version {version} saved as {payload.status}", user)
    db.commit()

    return {"ok": True, "id": form_id, "formNumber": number, "version": version, "status": payload.status}


@app.delete("/api/forms/{form_id}")
def delete_form(
    form_id: str,
    user: User = Depends(require_roles(ROLE_HOD, ROLE_FORM_CREATOR)),
    db: Session = Depends(get_db),
):
    form = db.get(Form, form_id)
    if not form:
        raise HTTPException(status_code=404, detail="Form not found")
    if form.status == "Issued" and user.role != ROLE_HOD:
        raise HTTPException(status_code=403, detail="Only HOD Admin can delete an Issued form")
    num = form.form_number
    for v in form.versions:
        if v.pdf_path:
            p = _resolve_data_path(v.pdf_path)
            if p.is_file():
                p.unlink(missing_ok=True)
    db.delete(form)
    _audit(db, "form.deleted", "form", form_id, f"Deleted form {num}", user)
    db.commit()
    return {"ok": True}


@app.get("/api/forms/{form_id}/versions/{version}/pdf")
def download_form_pdf(form_id: str, version: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    fv = db.scalar(select(FormVersion).where(FormVersion.form_id == form_id, FormVersion.version == version))
    if not fv or not fv.pdf_path:
        raise HTTPException(status_code=404, detail="Stored PDF not found")
    file_path = _resolve_data_path(fv.pdf_path)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Stored PDF file missing on disk")
    _audit(db, "form.pdf_downloaded", "form", form_id, f"Downloaded PDF version {version}", user)
    db.commit()
    return FileResponse(file_path, media_type="application/pdf", filename=f"{form_id}_v{version}.pdf")


def _audit_to_dict(a: AuditEvent) -> dict[str, Any]:
    return {
        "id": a.id,
        "event_type": a.event_type,
        "entity_type": a.entity_type,
        "entity_id": a.entity_id,
        "actor": a.actor,
        "actor_email": a.actor_email,
        "actor_role": a.actor_role,
        "detail": a.detail,
        "created_at": a.created_at,
    }


@app.get("/api/audit")
def list_audit(
    q: str = "",
    entityType: str = "",
    actor: str = "",
    _admin: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    stmt = select(AuditEvent)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                AuditEvent.event_type.ilike(like),
                AuditEvent.detail.ilike(like),
                AuditEvent.actor.ilike(like),
                AuditEvent.actor_email.ilike(like),
                AuditEvent.entity_id.ilike(like),
            )
        )
    if entityType.strip():
        stmt = stmt.where(AuditEvent.entity_type == entityType.strip())
    if actor.strip():
        like_actor = f"%{actor.strip()}%"
        stmt = stmt.where(or_(AuditEvent.actor.ilike(like_actor), AuditEvent.actor_email.ilike(like_actor)))
    rows = db.scalars(stmt.order_by(AuditEvent.id.desc()).limit(500)).all()
    return [_audit_to_dict(a) for a in rows]


@app.get("/api/audit/trace/{entity_type}/{entity_id}")
def entity_trace(
    entity_type: str,
    entity_id: str,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(AuditEvent)
        .where(AuditEvent.entity_type == entity_type, AuditEvent.entity_id == entity_id)
        .order_by(AuditEvent.id.desc())
        .limit(100)
    ).all()
    return [_audit_to_dict(a) for a in rows]


@app.get("/api/audit/export")
def export_audit_csv(
    _admin: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    rows = db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(2000)).all()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Timestamp (UTC)", "Event Type", "Entity Type", "Entity ID", "Actor", "Actor Email", "Actor Role", "Detail"])
    for a in rows:
        writer.writerow([a.id, a.created_at, a.event_type, a.entity_type, a.entity_id, a.actor, a.actor_email, a.actor_role, a.detail])
    return Response(
        content=buf.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="HAL_TEC_Audit_Trail.csv"'},
    )


# ---------------------------------------------------------------------------
# Stage II: PDF Extraction, Master Verification, Evaluation & Excel Export
# ---------------------------------------------------------------------------
def _find_master_version(db: Session, form_id: str | None, tender: str, part: str) -> FormVersion | None:
    if form_id:
        return db.scalar(
            select(FormVersion).where(FormVersion.form_id == form_id).order_by(FormVersion.version.desc())
        )
    if tender:
        form = db.scalar(
            select(Form)
            .where(Form.tender == tender, Form.part == part)
            .order_by(Form.updated_at.desc())
        )
        if form:
            return db.scalar(
                select(FormVersion).where(FormVersion.form_id == form.id).order_by(FormVersion.version.desc())
            )
    return None


def _process_pdf_batch(
    files: list[tuple[str, bytes]],
    db: Session,
    form_id: str | None = None,
) -> dict[str, Any]:
    vendors = []
    errors = []
    master_info = None

    for name, data in files:
        if len(data) > MAX_UPLOAD_BYTES:
            errors.append(f"{name}: exceeds 50 MB limit")
            continue
        try:
            extracted = extract_acroform_pdf(data, name)
            master_ver = _find_master_version(
                db, form_id, extracted["meta"].get("tender", ""), extracted["meta"].get("part", "")
            )
            if master_ver:
                ok, issues = verify_against_master_form(extracted, master_ver.data_json)
                extracted["master_match"] = ok
                extracted["master_issues"] = issues
                if not master_info:
                    master_info = {"formId": master_ver.form_id, "version": master_ver.version}
            else:
                extracted["master_match"] = False
                extracted["master_issues"] = []
            vendors.append(extracted)
        except Exception as exc:
            errors.append(f"{name}: {exc}")

    return {"vendors": vendors, "errors": errors, "master": master_info}


@app.post("/api/evaluate/extract")
async def extract_vendor_pdfs(
    files: list[UploadFile] = File(...),
    formId: str | None = FastAPIForm(default=None),
    user: User = Depends(require_roles(ROLE_HOD, ROLE_TEC_EVALUATOR)),
    db: Session = Depends(get_db),
):
    batch: list[tuple[str, bytes]] = []
    for f in files:
        batch.append((f.filename or "upload.pdf", await f.read()))
    res = _process_pdf_batch(batch, db, formId)
    _audit(
        db,
        "evaluation.extracted",
        "evaluation",
        formId or "batch",
        f"Extracted {len(res['vendors'])} vendor PDF(s) ({len(res['errors'])} errors)",
        user,
    )
    db.commit()
    return res


@app.post("/api/evaluate/sample")
def extract_sample_pdfs(
    formId: str | None = None,
    _user: User = Depends(require_roles(ROLE_HOD, ROLE_TEC_EVALUATOR)),
    db: Session = Depends(get_db),
):
    if not SAMPLES_DIR.is_dir():
        return {"vendors": [], "errors": ["No samples directory found"], "master": None}
    batch = [(p.name, p.read_bytes()) for p in sorted(SAMPLES_DIR.glob("*.pdf"))]
    return _process_pdf_batch(batch, db, formId)


@app.get("/api/evaluations")
def list_evaluations(q: str = "", status: str = "", _user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stmt = select(Evaluation)
    if q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Evaluation.statement_number.ilike(like),
                Evaluation.tender.ilike(like),
                Evaluation.part.ilike(like),
                Evaluation.product.ilike(like),
            )
        )
    if status.strip():
        stmt = stmt.where(Evaluation.status == status.strip())
    rows = db.scalars(stmt.order_by(Evaluation.updated_at.desc()).limit(200)).all()
    return [
        {
            "id": e.id,
            "statement_number": e.statement_number,
            "form_id": e.form_id,
            "form_version": e.form_version,
            "tender": e.tender,
            "part": e.part,
            "product": e.product,
            "qty": e.qty,
            "revision": e.revision,
            "status": e.status,
            "master_verified": e.master_verified,
            "excel_path": e.excel_path,
            "vendor_count": len(e.submissions),
            "created_by": e.created_by,
            "updated_by": e.updated_by or e.created_by,
            "updated_at": e.updated_at,
        }
        for e in rows
    ]


@app.get("/api/evaluations/{evaluation_id}")
def get_evaluation(evaluation_id: str, _user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ev = db.get(Evaluation, evaluation_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    return {
        "evaluation": {
            "id": ev.id,
            "statement_number": ev.statement_number,
            "form_id": ev.form_id,
            "form_version": ev.form_version,
            "status": ev.status,
            "master_verified": ev.master_verified,
            "excel_path": ev.excel_path,
            "created_by": ev.created_by,
            "updated_by": ev.updated_by or ev.created_by,
            "created_at": ev.created_at,
            "updated_at": ev.updated_at,
        },
        "meta": {
            "tender": ev.tender,
            "part": ev.part,
            "product": ev.product,
            "qty": ev.qty,
            "revision": ev.revision,
        },
        "rows": json.loads(ev.rows_json),
        "vendors": [
            {
                "submissionId": s.id,
                "file": s.filename,
                "vendor": s.vendor_name,
                "decision": s.decision,
                "master_match": s.master_match,
                "rows": {
                    r.requirement_id: {
                        "raw": r.raw_compliance,
                        "status": r.reviewed_status,
                        "remarks": r.remarks,
                    }
                    for r in s.responses
                },
            }
            for s in ev.submissions
        ],
    }


@app.post("/api/evaluations")
def save_evaluation(
    payload: EvaluationSaveRequest,
    user: User = Depends(require_roles(ROLE_HOD, ROLE_TEC_EVALUATOR)),
    db: Session = Depends(get_db),
):
    if payload.status not in ALLOWED_EVALUATION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid evaluation status")
    if not payload.vendors:
        raise HTTPException(status_code=400, detail="At least one vendor submission is required")

    vendor_dicts = [v.model_dump() for v in payload.vendors]
    counts = recompute_all_decisions(vendor_dicts)

    now = utc_now_iso()
    eval_id = payload.evaluationId or str(uuid.uuid4())
    existing = db.get(Evaluation, eval_id)

    if existing:
        if existing.status == "Finalized":
            raise HTTPException(status_code=409, detail="Finalized evaluation statements are immutable")
        ev = existing
        ev.status = payload.status
        ev.tender = payload.meta.get("tender", "")[:100]
        ev.part = payload.meta.get("part", "")[:100]
        ev.product = payload.meta.get("product", "")[:200]
        ev.qty = payload.meta.get("qty", "")[:100]
        ev.revision = payload.meta.get("revision", "")[:40]
        ev.rows_json = json.dumps([r.model_dump() for r in payload.rows], ensure_ascii=False)
        ev.updated_by = user.full_name[:100]
        ev.updated_at = now
        ev.submissions.clear()
        db.flush()
        event = "evaluation.updated"
    else:
        year_prefix = f"TEC-EVAL-{datetime.now().year}-"
        max_seq = 0
        for num in db.scalars(select(Evaluation.statement_number).where(Evaluation.statement_number.like(f"{year_prefix}%"))).all():
            try:
                max_seq = max(max_seq, int(num.split("-")[-1]))
            except ValueError:
                pass
        stmt_num = f"{year_prefix}{max_seq + 1:06d}"
        ev = Evaluation(
            id=eval_id,
            statement_number=stmt_num,
            form_id=payload.formId,
            form_version=payload.formVersion,
            tender=payload.meta.get("tender", "")[:100],
            part=payload.meta.get("part", "")[:100],
            product=payload.meta.get("product", "")[:200],
            qty=payload.meta.get("qty", "")[:100],
            revision=payload.meta.get("revision", "")[:40],
            status=payload.status,
            master_verified=bool(payload.formId),
            rows_json=json.dumps([r.model_dump() for r in payload.rows], ensure_ascii=False),
            created_by=user.full_name[:100],
            updated_by=user.full_name[:100],
            created_at=now,
            updated_at=now,
        )
        db.add(ev)
        event = "evaluation.created"

    rows_by_id = {r.id: r for r in payload.rows}
    for vdict in vendor_dicts:
        sub = Submission(
            evaluation=ev,
            filename=vdict["file"][:255],
            vendor_name=vdict["vendor"][:200],
            pdf_sha256=hashlib.sha256(f"{vdict['file']}:{vdict['vendor']}".encode()).hexdigest(),
            decision=vdict["decision"],
            master_match=bool(payload.formId),
            created_at=now,
        )
        for rid, rdata in vdict["rows"].items():
            rmeta = rows_by_id.get(rid)
            sub.responses.append(
                VendorResponse(
                    requirement_id=rid,
                    serial=rmeta.serial if rmeta else "",
                    classification=rmeta.classification if rmeta else "",
                    description=rmeta.description if rmeta else "",
                    raw_compliance=rdata.get("raw", ""),
                    reviewed_status=rdata.get("status", "Review Required"),
                    remarks=rdata.get("remarks", ""),
                )
            )
        db.add(sub)

    _audit(
        db,
        event,
        "evaluation",
        eval_id,
        f"{ev.statement_number} ({ev.tender}) saved as {ev.status} with {counts['received']} vendors",
        user,
    )
    db.commit()

    return {
        "ok": True,
        "id": eval_id,
        "statementNumber": ev.statement_number,
        "status": ev.status,
        "counts": counts,
    }


@app.post("/api/evaluations/export")
def export_evaluation_excel(
    payload: ExportRequest,
    user: User = Depends(require_roles(ROLE_HOD, ROLE_TEC_EVALUATOR)),
    db: Session = Depends(get_db),
):
    vendor_dicts = [v.model_dump() for v in payload.vendors]
    recompute_all_decisions(vendor_dicts)
    row_dicts = [r.model_dump() for r in payload.rows]

    xlsx_bytes = generate_comparative_excel(payload.meta, row_dicts, vendor_dicts)
    tender_safe = _safe_filename(payload.meta.get("tender") or "Statement")
    filename = f"TEC_Statement_{tender_safe}.xlsx"

    if payload.evaluationId:
        ev = db.get(Evaluation, payload.evaluationId)
        if ev:
            out_path = EXPORTS_DIR / f"{ev.statement_number}_{tender_safe}.xlsx"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(xlsx_bytes)
            ev.excel_path = _store_data_path(out_path)
            ev.updated_at = utc_now_iso()
            _audit(db, "evaluation.exported", "evaluation", ev.id, f"Exported {out_path.name}", user)
            db.commit()

    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.delete("/api/evaluations/{evaluation_id}")
def delete_evaluation(
    evaluation_id: str,
    user: User = Depends(require_roles(ROLE_HOD, ROLE_TEC_EVALUATOR)),
    db: Session = Depends(get_db),
):
    ev = db.get(Evaluation, evaluation_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    if ev.status == "Finalized" and user.role != ROLE_HOD:
        raise HTTPException(status_code=403, detail="Only HOD Admin can delete a Finalized statement")
    stmt_num = ev.statement_number
    if ev.excel_path:
        p = _resolve_data_path(ev.excel_path)
        if p.is_file():
            p.unlink(missing_ok=True)
    db.delete(ev)
    _audit(db, "evaluation.deleted", "evaluation", evaluation_id, f"Deleted {stmt_num}", user)
    db.commit()
    return {"ok": True}


@app.post("/api/evaluations/{evaluation_id}/reopen")
def reopen_evaluation(
    evaluation_id: str,
    user: User = Depends(require_roles(ROLE_HOD)),
    db: Session = Depends(get_db),
):
    ev = db.get(Evaluation, evaluation_id)
    if not ev:
        raise HTTPException(status_code=404, detail="Evaluation not found")
    ev.status = "Reviewed"
    ev.updated_by = user.full_name[:100]
    ev.updated_at = utc_now_iso()
    _audit(db, "evaluation.reopened", "evaluation", evaluation_id, f"Reopened {ev.statement_number} to Reviewed", user)
    db.commit()
    return {"ok": True, "status": ev.status}


@app.get("/api/evaluations/{evaluation_id}/download")
def download_saved_excel(
    evaluation_id: str,
    _user: User = Depends(require_roles(ROLE_HOD, ROLE_TEC_EVALUATOR)),
    db: Session = Depends(get_db),
):
    ev = db.get(Evaluation, evaluation_id)
    if not ev or not ev.excel_path:
        raise HTTPException(status_code=404, detail="Saved Excel statement not found")
    file_path = _resolve_data_path(ev.excel_path)
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Excel file missing on disk")
    return FileResponse(
        file_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=file_path.name,
    )


# ---------------------------------------------------------------------------
# HTML Page Routes (Unified Stage I + Stage II)
# ---------------------------------------------------------------------------
@app.get("/login", response_class=HTMLResponse)
def login_page():
    login_template = TEMPLATES_DIR / "login.html"
    if not HOSTED_PROTOTYPE:
        return FileResponse(login_template)
    html = re.sub(
        r"<!-- offline-demo:start -->.*?<!-- offline-demo:end -->",
        "",
        login_template.read_text(encoding="utf-8"),
        flags=re.DOTALL,
    )
    return HTMLResponse(html)


@app.get("/", response_class=HTMLResponse)
@app.get("/dashboard", response_class=HTMLResponse)
@app.get("/forms", response_class=HTMLResponse)
@app.get("/forms/new", response_class=HTMLResponse)
@app.get("/forms/{form_id}", response_class=HTMLResponse)
@app.get("/templates", response_class=HTMLResponse)
@app.get("/evaluate", response_class=HTMLResponse)
@app.get("/statements", response_class=HTMLResponse)
@app.get("/audit", response_class=HTMLResponse)
@app.get("/admin", response_class=HTMLResponse)
def portal_page(request: Request, db: Session = Depends(get_db)):
    user = _resolve_session_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=302)
    return FileResponse(TEMPLATES_DIR / "portal.html")
