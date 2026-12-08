"""Pydantic schemas for Stage I & Stage II API contracts."""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=1, max_length=120)
    remember: bool = False


class UserCreateRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=120)
    fullName: str = Field(..., min_length=2, max_length=120)
    department: str = Field(default="Overhaul Division", max_length=120)
    role: str
    password: str = Field(..., min_length=4, max_length=120)


class UserUpdateRequest(BaseModel):
    fullName: str | None = Field(default=None, min_length=2, max_length=120)
    role: str | None = None
    isActive: bool | None = None
    department: str | None = Field(default=None, max_length=120)


class PasswordResetRequest(BaseModel):
    password: str = Field(..., min_length=4, max_length=120)


class SelfPasswordChangeRequest(BaseModel):
    currentPassword: str = Field(..., min_length=1, max_length=120)
    newPassword: str = Field(..., min_length=4, max_length=120)


class ProfileUpdateRequest(BaseModel):
    fullName: str | None = Field(default=None, min_length=2, max_length=120)
    department: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    designation: str | None = Field(default=None, max_length=80)
    avatarData: str | None = Field(default=None, max_length=600_000)


class TemplateCreate(BaseModel):
    id: str | None = None
    name: str = Field(..., min_length=1, max_length=200)
    data: dict[str, Any]
    updatedAt: str | None = None


class FormSaveRequest(BaseModel):
    formId: str | None = None
    status: str = "Draft"
    changeNote: str = "Saved from form generator"
    actor: str = "Local Administrator"
    data: dict[str, Any]
    pdfBase64: str | None = None


class EvaluationRowInput(BaseModel):
    id: str
    label: str
    description: str = ""
    classification: str = ""
    serial: str = ""


class VendorRowInput(BaseModel):
    raw: str = ""
    status: str = "Review Required"
    remarks: str = ""


class VendorSubmissionInput(BaseModel):
    submissionId: int | None = None
    file: str
    vendor: str = ""
    decision: Literal["Acceptable", "Not Acceptable", "Review Required"] | None = None
    rows: dict[str, VendorRowInput]


class EvaluationSaveRequest(BaseModel):
    evaluationId: str | None = None
    formId: str | None = None
    formVersion: int | None = None
    status: str = "Draft"
    actor: str = "Local Administrator"
    meta: dict[str, str]
    rows: list[EvaluationRowInput]
    vendors: list[VendorSubmissionInput]


class ExportRequest(BaseModel):
    evaluationId: str | None = None
    meta: dict[str, str]
    rows: list[EvaluationRowInput]
    vendors: list[VendorSubmissionInput]
