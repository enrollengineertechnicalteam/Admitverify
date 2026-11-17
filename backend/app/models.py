"""Database schema v1 — scope document section 11.

Configuration tables describe *what is required and how to check it*; transaction
tables hold *what each student uploaded and what was found*. Config rows that feed
a report are versioned so old reports can be reproduced.

Tables marked "Sprint 1" are used by the current API; the rest are created now so the
schema is stable for Sprints 2-5.
"""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    LargeBinary,
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    false,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Index,
    TypeDecorator,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def uuid_str() -> str:
    return str(uuid.uuid4())


def _enum(cls):
    # Store enum *values* as plain strings; no native PG enum so adding a value
    # later is a code change, not a migration.
    return Enum(cls, native_enum=False, values_callable=lambda e: [m.value for m in e], length=32)


class TZDateTime(TypeDecorator):
    """timestamptz that always round-trips as timezone-aware UTC (SQLite drops tzinfo)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


# ─────────────────────────── enums ───────────────────────────


class Role(str, enum.Enum):
    super_admin = "super_admin"
    counsellor = "counsellor"


class StudentStatus(str, enum.Enum):
    invited = "invited"
    link_opened = "link_opened"
    uploading = "uploading"
    submitted = "submitted"
    report_ready = "report_ready"
    reviewed = "reviewed"
    needs_reupload = "needs_reupload"


class Requirement(str, enum.Enum):
    mandatory = "mandatory"
    optional = "optional"
    conditional = "conditional"


class Severity(str, enum.Enum):
    blocker = "blocker"
    warning = "warning"
    info = "info"


class EmailKind(str, enum.Enum):
    invite = "invite"
    otp = "otp"


class EmailStatus(str, enum.Enum):
    queued = "queued"
    sent = "sent"
    failed = "failed"
    bounced = "bounced"
    opened = "opened"


# ─────────────────────── configuration tables ───────────────────────


class AdmissionYear(Base):
    __tablename__ = "admission_year"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(16), unique=True)  # "2026-27"
    start_year: Mapped[int] = mapped_column(Integer, unique=True)  # 2026 — used in Registration ID
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)


class Category(Base):
    __tablename__ = "category"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(80))
    is_reserved: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class AddonFlag(Base):
    __tablename__ = "addon_flag"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16), unique=True)  # PWD, DEFENCE, ORPHAN, TFWS
    name: Mapped[str] = mapped_column(String(80))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class CasteMaster(Base):
    __tablename__ = "caste_master"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    caste_name_en: Mapped[str] = mapped_column(String(120))
    caste_name_mr: Mapped[str | None] = mapped_column(String(120))
    category_id: Mapped[int] = mapped_column(ForeignKey("category.id"))
    serial_no: Mapped[str | None] = mapped_column(String(16))


class DocumentType(Base):
    __tablename__ = "document_type"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    allows_multi_page: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    variants: Mapped[list[DocumentVariant]] = relationship(back_populates="document_type")


class DocumentVariant(Base):
    __tablename__ = "document_variant"
    __table_args__ = (UniqueConstraint("document_type_id", "name"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_type_id: Mapped[int] = mapped_column(ForeignKey("document_type.id"))
    name: Mapped[str] = mapped_column(String(120))
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    language_note: Mapped[str | None] = mapped_column(String(120))
    document_type: Mapped[DocumentType] = relationship(back_populates="variants")


class CategoryRequirement(Base):
    __tablename__ = "category_requirement"
    __table_args__ = (UniqueConstraint("category_id", "document_type_id", "year_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("category.id"))
    document_type_id: Mapped[int] = mapped_column(ForeignKey("document_type.id"))
    year_id: Mapped[int] = mapped_column(ForeignKey("admission_year.id"))
    requirement: Mapped[Requirement] = mapped_column(_enum(Requirement))
    condition_json: Mapped[dict | None] = mapped_column(JSONType)


class SampleDocument(Base):
    __tablename__ = "sample_document"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("document_variant.id"))
    file_key: Mapped[str] = mapped_column(String(255))
    annotations_json: Mapped[dict | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class ExtractionField(Base):
    __tablename__ = "extraction_field"
    __table_args__ = (UniqueConstraint("variant_id", "field_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    variant_id: Mapped[int] = mapped_column(ForeignKey("document_variant.id"))
    field_key: Mapped[str] = mapped_column(String(64))
    label: Mapped[str] = mapped_column(String(120))
    data_type: Mapped[str] = mapped_column(String(32))  # text | date | number | subject_marks
    is_mandatory: Mapped[bool] = mapped_column(Boolean, default=False)
    min_confidence: Mapped[float] = mapped_column(Float, default=0.85)


class Rule(Base):
    __tablename__ = "rule"
    __table_args__ = (UniqueConstraint("code", "year_id", "version"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(16))  # E1, C4, X1 …
    name: Mapped[str] = mapped_column(String(120))
    year_id: Mapped[int] = mapped_column(ForeignKey("admission_year.id"))
    applies_to_json: Mapped[dict | None] = mapped_column(JSONType)
    logic_type: Mapped[str] = mapped_column(String(32))  # threshold | presence | date_validity | match | formula
    params_json: Mapped[dict | None] = mapped_column(JSONType)
    severity: Mapped[Severity] = mapped_column(_enum(Severity))
    message_template: Mapped[str] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


# ─────────────────────── transaction tables ───────────────────────


class AppUser(Base):
    """Admins and counsellors (Sprint 1)."""

    __tablename__ = "app_user"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    role: Mapped[Role] = mapped_column(_enum(Role))
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    totp_secret: Mapped[str | None] = mapped_column(String(64))
    totp_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Bumped on password / 2FA reset or deactivation; invalidates outstanding sessions.
    session_epoch: Mapped[int] = mapped_column(Integer, default=0)
    last_login_at: Mapped[datetime | None] = mapped_column(TZDateTime())
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class RegistrationCounter(Base):
    """One row per admission year; issues AV-<year>-<seq> IDs without gaps from races."""

    __tablename__ = "registration_counter"
    start_year: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_seq: Mapped[int] = mapped_column(Integer, default=0)


class Student(Base):
    """Sprint 1."""

    __tablename__ = "student"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    registration_id: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    mobile: Mapped[str | None] = mapped_column(String(10), unique=True)  # optional; 10-digit Indian mobile, no +91
    dob: Mapped[date] = mapped_column(Date)
    father_name: Mapped[str | None] = mapped_column(String(160))
    ssc_board: Mapped[str | None] = mapped_column(String(32))  # board of the 10th marksheet
    hsc_board: Mapped[str | None] = mapped_column(String(32))  # board of the 12th marksheet; the two can differ
    caste_category: Mapped[str | None] = mapped_column(String(16))  # General | SEBC | SBC | VJ | NT | NT-B | NT-C | NT-D | VJNT | OBC | SC | ST | EWS
    defence_quota: Mapped[bool] = mapped_column(Boolean, default=False)
    pwd_quota: Mapped[bool] = mapped_column(Boolean, default=False)
    ssc_score_mode: Mapped[str] = mapped_column(String(12), default="percentage", server_default="percentage")  # percentage | cgpa
    hsc_score_mode: Mapped[str] = mapped_column(String(12), default="percentage", server_default="percentage")
    ssc_total_marks: Mapped[float | None] = mapped_column(Float)  # a percentage (0-100) or a CGPA (0-10), per ssc_score_mode
    hsc_total_marks: Mapped[float | None] = mapped_column(Float)
    cet_marks: Mapped[float | None] = mapped_column(Float)
    jee_marks: Mapped[float | None] = mapped_column(Float)
    year_id: Mapped[int] = mapped_column(ForeignKey("admission_year.id"))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("category.id"))  # chosen by student (Sprint 2)
    flags: Mapped[list | None] = mapped_column(JSONType)  # add-on flag codes
    counsellor_id: Mapped[str] = mapped_column(ForeignKey("app_user.id"))
    status: Mapped[StudentStatus] = mapped_column(_enum(StudentStatus), default=StudentStatus.invited)
    status_changed_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    consent_accepted_at: Mapped[datetime | None] = mapped_column(TZDateTime())  # student ticked the declaration and shared their uploads
    counsellor_declaration_at: Mapped[datetime | None] = mapped_column(TZDateTime())  # counsellor confirmed manual verification
    created_by_id: Mapped[str] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, onupdate=utcnow)

    year: Mapped[AdmissionYear] = relationship()
    category: Mapped[Category | None] = relationship()
    counsellor: Mapped[AppUser] = relationship(foreign_keys=[counsellor_id])

    __table_args__ = (Index("ix_student_status", "status"), Index("ix_student_counsellor", "counsellor_id"))


class InviteToken(Base):
    """Sprint 1. Only the SHA-256 of the token is stored."""

    __tablename__ = "invite_token"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    student_id: Mapped[str] = mapped_column(ForeignKey("student.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by_id: Mapped[str] = mapped_column(ForeignKey("app_user.id"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(TZDateTime())
    opened_at: Mapped[datetime | None] = mapped_column(TZDateTime())  # first time the link was opened
    used_at: Mapped[datetime | None] = mapped_column(TZDateTime())  # OTP verified — single use consumed
    revoked_at: Mapped[datetime | None] = mapped_column(TZDateTime())


class OtpCode(Base):
    """Sprint 1. 6-digit email OTP bound to one invite token."""

    __tablename__ = "otp_code"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    invite_id: Mapped[str] = mapped_column(ForeignKey("invite_token.id"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(TZDateTime())
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed_at: Mapped[datetime | None] = mapped_column(TZDateTime())


class EmailMessage(Base):
    """Sprint 1. Delivery log for every email (FR-1.4). Body is not stored (it can hold an OTP)."""

    __tablename__ = "email_message"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    student_id: Mapped[str | None] = mapped_column(ForeignKey("student.id"), index=True)
    invite_id: Mapped[str | None] = mapped_column(ForeignKey("invite_token.id"))
    kind: Mapped[EmailKind] = mapped_column(_enum(EmailKind))
    to_address: Mapped[str] = mapped_column(String(254))
    subject: Mapped[str] = mapped_column(String(255))
    status: Mapped[EmailStatus] = mapped_column(_enum(EmailStatus), default=EmailStatus.queued)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(TZDateTime())
    opened_at: Mapped[datetime | None] = mapped_column(TZDateTime())


class Upload(Base):
    __tablename__ = "upload"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    student_id: Mapped[str] = mapped_column(ForeignKey("student.id"), index=True)
    document_type_id: Mapped[int | None] = mapped_column(ForeignKey("document_type.id"))
    variant_id: Mapped[int | None] = mapped_column(ForeignKey("document_variant.id"))
    file_key: Mapped[str] = mapped_column(String(255))  # path under upload_dir
    # Direct-upload portal: one current upload per checklist slot (mht_cet, jee, ssc, hsc, lc, caste, ...).
    doc_key: Mapped[str | None] = mapped_column(String(24), index=True)
    filename: Mapped[str | None] = mapped_column(String(255))
    content_type: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="uploaded")  # uploaded | extracted | verified | mismatch | failed
    remarks: Mapped[str | None] = mapped_column(Text)
    extracted_json: Mapped[dict | None] = mapped_column(JSONType)  # AI extraction output
    verify_json: Mapped[dict | None] = mapped_column(JSONType)  # {"rows": [...], "flags": [...]}
    pages: Mapped[int] = mapped_column(Integer, default=1)
    quality_score: Mapped[float | None] = mapped_column(Float)
    is_blurry: Mapped[bool] = mapped_column(Boolean, default=False)  # very blurry/tiny scan, or the AI could not read it
    # The file itself, kept beside the copy on disk: free hosts wipe the disk on restart, and ensure_upload_file() restores it from here.
    # Deferred, so listing uploads never loads megabytes.
    file_bytes: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True, deferred=True)
    uploaded_by_id: Mapped[str | None] = mapped_column(ForeignKey("app_user.id"))  # set when counsellor uploads on behalf
    uploaded_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)
    # A new upload is a draft: admins see it only after the student ticks the declaration and clicks Share Documents.
    shared_with_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Manual admin review. A re-upload is a new row, so it starts PENDING again with no query attached.
    admin_review_status: Mapped[str] = mapped_column(String(16), default="PENDING")  # PENDING | APPROVED | REJECTED
    rejection_reason: Mapped[str | None] = mapped_column(Text)  # the query the admin sent the student
    reviewed_at: Mapped[datetime | None] = mapped_column(TZDateTime())
    reviewed_by_id: Mapped[str | None] = mapped_column(ForeignKey("app_user.id"))


class VerificationRun(Base):
    __tablename__ = "verification_run"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    student_id: Mapped[str] = mapped_column(ForeignKey("student.id"), index=True)
    rule_set_version: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(TZDateTime())
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="queued")


class Extraction(Base):
    __tablename__ = "extraction"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("verification_run.id"), index=True)
    upload_id: Mapped[str] = mapped_column(ForeignKey("upload.id"))
    field_key: Mapped[str] = mapped_column(String(64))
    value: Mapped[str | None] = mapped_column(Text)
    value_original_script: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    page: Mapped[int | None] = mapped_column(Integer)
    bbox: Mapped[list | None] = mapped_column(JSONType)
    source: Mapped[str | None] = mapped_column(String(8))  # llm | ocr | both
    state: Mapped[str | None] = mapped_column(String(16))  # verified | disagree | unreadable


class Finding(Base):
    __tablename__ = "finding"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("verification_run.id"), index=True)
    rule_code: Mapped[str] = mapped_column(String(16))
    severity: Mapped[Severity] = mapped_column(_enum(Severity))
    result: Mapped[str] = mapped_column(String(16))  # pass | fail | needs_review
    message: Mapped[str] = mapped_column(Text)
    evidence_json: Mapped[dict | None] = mapped_column(JSONType)
    reviewer_action: Mapped[str | None] = mapped_column(String(16))  # confirmed | overridden
    reviewer_note: Mapped[str | None] = mapped_column(Text)
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("app_user.id"))


class Report(Base):
    __tablename__ = "report"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid_str)
    run_id: Mapped[str] = mapped_column(ForeignKey("verification_run.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    file_key: Mapped[str] = mapped_column(String(255))
    generated_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)


class Notification(Base):
    __tablename__ = "notification"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("app_user.id"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    payload_json: Mapped[dict | None] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(TZDateTime())


class FieldRequirement(Base):
    """Super Admin switches: is a registration field (`father_name`, `ssc_total_marks`, ...) or a document slot (`doc.ssc`) mandatory?
    A missing row means the built-in default (see app/requirements.py)."""

    __tablename__ = "field_requirement"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    required: Mapped[bool] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, onupdate=utcnow)


class AuditLog(Base):
    """Append-only (FR-7.1). Sprint 1 writes every login, view, registration and invite action."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    actor_type: Mapped[str] = mapped_column(String(16))  # user | student | system | anonymous
    actor_id: Mapped[str | None] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str | None] = mapped_column(String(32))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail_json: Mapped[dict | None] = mapped_column(JSONType)
    ip: Mapped[str | None] = mapped_column(String(64))
    at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow, index=True)


class LlmCall(Base):
    __tablename__ = "llm_call"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("verification_run.id"), index=True)
    agent: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(64))
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    cost: Mapped[float | None] = mapped_column(Float)
    at: Mapped[datetime] = mapped_column(TZDateTime(), default=utcnow)
