"""SQLAlchemy ORM models for Stage I (Form Control) and Stage II (Evaluation & Statements)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    department: Mapped[str] = mapped_column(String(120), nullable=False, default="Overhaul Division")
    phone: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    designation: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    avatar_data: Mapped[str] = mapped_column(Text, nullable=False, default="")
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    issued_by: Mapped[str] = mapped_column(String(120), nullable=False, default="System")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)


class Template(Base):
    __tablename__ = "templates"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
    data_json: Mapped[str] = mapped_column(Text, nullable=False)


class FormReference(Base):
    __tablename__ = "form_references"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    pdf: Mapped[bytes] = mapped_column(LargeBinary, nullable=False, deferred=True)


class Form(Base):
    __tablename__ = "forms"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    form_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    tender: Mapped[str] = mapped_column(String(100), nullable=False, default="", index=True)
    part: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    product: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Draft", index=True)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_by: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso, index=True)
    archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    versions: Mapped[list["FormVersion"]] = relationship(
        back_populates="form", cascade="all, delete-orphan", order_by="FormVersion.version.desc()"
    )


class FormVersion(Base):
    __tablename__ = "form_versions"
    __table_args__ = (UniqueConstraint("form_id", "version", name="uq_form_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    form_id: Mapped[str] = mapped_column(ForeignKey("forms.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    data_json: Mapped[str] = mapped_column(Text, nullable=False)
    change_note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    pdf_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pdf_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)

    form: Mapped["Form"] = relationship(back_populates="versions")


class Evaluation(Base):
    __tablename__ = "evaluations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    statement_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    form_id: Mapped[str | None] = mapped_column(ForeignKey("forms.id", ondelete="SET NULL"), nullable=True, index=True)
    form_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tender: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    part: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    product: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    qty: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    revision: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="Draft", index=True)
    master_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    rows_json: Mapped[str] = mapped_column(Text, nullable=False)
    excel_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, default="Local Administrator")
    updated_by: Mapped[str] = mapped_column(String(100), nullable=False, default="")
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso, index=True)

    submissions: Mapped[list["Submission"]] = relationship(
        back_populates="evaluation", cascade="all, delete-orphan", order_by="Submission.id.asc()"
    )


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluation_id: Mapped[str] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    vendor_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    pdf_path: Mapped[str | None] = mapped_column(String(300), nullable=True)
    pdf_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False, default="Review Required")
    master_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso)

    evaluation: Mapped["Evaluation"] = relationship(back_populates="submissions")
    responses: Mapped[list["VendorResponse"]] = relationship(
        back_populates="submission", cascade="all, delete-orphan", order_by="VendorResponse.id.asc()"
    )


class VendorResponse(Base):
    __tablename__ = "vendor_responses"
    __table_args__ = (UniqueConstraint("submission_id", "requirement_id", name="uq_submission_req"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False, index=True)
    requirement_id: Mapped[str] = mapped_column(String(64), nullable=False)
    serial: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    classification: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    raw_compliance: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    reviewed_status: Mapped[str] = mapped_column(String(32), nullable=False, default="Review Required")
    remarks: Mapped[str] = mapped_column(Text, nullable=False, default="")

    submission: Mapped["Submission"] = relationship(back_populates="responses")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    actor: Mapped[str] = mapped_column(String(100), nullable=False)
    actor_email: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    actor_role: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    ip_address: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    detail: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default=utc_now_iso, index=True)
