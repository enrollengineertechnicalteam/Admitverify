from __future__ import annotations

import math
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .models import EmailKind, EmailStatus, Role, StudentStatus

MOBILE_RE = re.compile(r"^\d{10}$")


def check_mobile(value: str) -> str:
    """Exactly ten digits, nothing else: no +91, spaces or leading 0."""
    if not MOBILE_RE.fullmatch(value):
        raise ValueError("Enter exactly 10 digits, numbers only.")
    return value


def normalise_name(value: str) -> str:
    name = re.sub(r"\s+", " ", (value or "").strip())
    if len(name) < 2:
        raise ValueError("Enter the full name as printed on the 12th marksheet.")
    if re.search(r"[<>{}\[\]\\/@#$%^*=+|~`\d]", name):
        raise ValueError("Name can contain only letters, spaces, dots, apostrophes and hyphens.")
    return name


def check_dob(value: date) -> date:
    today = date.today()
    age = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
    if not 13 <= age <= 35:
        raise ValueError("Check the date of birth — the student would be %d years old." % age)
    return value


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ── auth ──
class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class UserOut(ORM):
    id: str
    role: Role
    name: str
    email: str
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class LoginOut(UserOut):
    mfa_required: bool = False  # sign-in is a single step; kept so clients can tell


class UserCreateIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    role: Role = Role.counsellor
    password: str = Field(min_length=10, max_length=200)


class ApprovalStatOut(BaseModel):
    id: str
    name: str
    email: str
    role: str
    is_active: bool
    documents_approved: int
    students_touched: int  # students with at least one document this person approved
    students_fully_approved: int  # of those, students whose every required document is now approved
    last_approved_at: datetime | None = None


class UserPatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=200)


class CounsellorRef(ORM):
    id: str
    name: str


# ── students ──
GMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@gmail\.com$")

def check_score(v: float | None, mode: str) -> float | None:
    """Percentage: 0-100. CGPA: 0-10. Either way at most 2 decimal places (92.17, 9.74)."""
    if v is None:
        return None
    top, name = (10, "CGPA") if mode == "cgpa" else (100, "Percentage")
    d = Decimal(repr(float(v))) if math.isfinite(v) else None
    if d is None or not 0 <= d <= top or d.as_tuple().exponent < -2:
        raise ValueError(f"{name} must be between 0 and {top} with up to 2 decimal places")
    return v


def _key(v: str) -> str:
    return re.sub(r"\s+", "", v).lower()


def _alias(v, aliases: dict[str, str], values: tuple[str, ...]):
    if not isinstance(v, str):
        return v
    k = _key(v)
    return aliases.get(k) or next((x for x in values if _key(x) == k), v.strip())


CATEGORY_VALUES = ("General", "SEBC", "SBC", "VJ", "NT", "NT-B", "NT-C", "NT-D", "VJNT", "OBC", "SC", "ST", "EWS")
CATEGORY_ALIASES = {
    "open": "General", "open/general": "General", "vj/dt(a)": "VJ", "vj/dt": "VJ", "dt(a)": "VJ", "vjdt": "VJ",
    "nt-b(nt-1)": "NT-B", "nt-c(nt-2)": "NT-C", "nt-d(nt-3)": "NT-D", "nt-1": "NT-B", "nt-2": "NT-C", "nt-3": "NT-D",
}
BOARD_VALUES = ("Maharashtra State Board", "CBSE", "ICSE / CISCE", "IB / IGCSE", "ICSE / ISC", "IB", "NIOS", "Other State Board")
BOARD_ALIASES = {
    "maharashtra": "Maharashtra State Board", "maharashtraboard": "Maharashtra State Board", "msbshse": "Maharashtra State Board",
    "icse": "ICSE / CISCE", "cisce": "ICSE / CISCE", "icse/cisce": "ICSE / CISCE", "igcse": "IB / IGCSE",
    "other": "Other State Board", "otherboard": "Other State Board",
}
HSC_ALIASES = {"icse": "ICSE / ISC", "isc": "ICSE / ISC", "ib/igcse": "IB", "igcse": "IB"}


class StudentIn(BaseModel):
    student_name_ssc: str
    father_name: str | None = None
    dob: date
    ssc_board: Literal["Maharashtra State Board", "CBSE", "ICSE / CISCE", "IB / IGCSE", "NIOS", "Other State Board"]
    hsc_board: Literal["Maharashtra State Board", "CBSE", "ICSE / ISC", "IB", "NIOS", "Other State Board"]
    category: Literal["General", "SEBC", "SBC", "VJ", "NT", "NT-B", "NT-C", "NT-D", "VJNT", "OBC", "SC", "ST", "EWS"]
    defence_quota: bool = False
    pwd_quota: bool = False
    email: str
    mobile: str | None = None
    ssc_score_mode: Literal["percentage", "cgpa"] = "percentage"
    ssc_total_marks: float | None = None  # a percentage (0-100) or a CGPA (0-10), at most 2 decimals; may be left out
    hsc_score_mode: Literal["percentage", "cgpa"] = "percentage"
    hsc_total_marks: float | None = None
    cet_marks: float | None = None  # entrance percentiles are percentages
    jee_marks: float | None = None
    year_id: int | None = None
    counsellor_id: str | None = None  # ignored: a student always belongs to whoever registered them

    @field_validator("ssc_score_mode", "hsc_score_mode", mode="before")
    @classmethod
    def _mode(cls, v):
        if v in (None, ""):
            return "percentage"
        k = str(v).strip().lower()
        return {"%": "percentage", "percent": "percentage", "percentage": "percentage", "cgpa": "cgpa"}.get(k, k)

    @field_validator("ssc_total_marks", "hsc_total_marks", "cet_marks", "jee_marks")
    @classmethod
    def _score(cls, v: float | None, info) -> float | None:
        mode = info.data.get(info.field_name.split("_")[0] + "_score_mode", "percentage")  # ssc_ / hsc_; cet and jee fall back to percentage
        return check_score(v, "cgpa" if mode == "cgpa" and info.field_name.startswith(("ssc", "hsc")) else "percentage")

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, v):
        """Accepts the dropdown's own labels ("Open / General", "NT-B (NT-1)") as well as the stored values, in any case."""
        return _alias(v, CATEGORY_ALIASES, CATEGORY_VALUES)

    @field_validator("ssc_board", "hsc_board", mode="before")
    @classmethod
    def _board(cls, v, info):
        hsc = info.field_name == "hsc_board"
        return _alias(v, {**BOARD_ALIASES, **HSC_ALIASES} if hsc else BOARD_ALIASES, BOARD_VALUES)

    @field_validator("student_name_ssc")
    @classmethod
    def _name(cls, v: str) -> str:
        return normalise_name(v)

    @field_validator("father_name")
    @classmethod
    def _father(cls, v: str | None) -> str | None:
        return normalise_name(v) if v and v.strip() else None  # blank is fine here; the Super Admin's switch decides whether it is allowed

    @field_validator("mobile")
    @classmethod
    def _mobile(cls, v: str | None) -> str | None:
        return check_mobile(v.strip()) if v and v.strip() else None

    @field_validator("dob")
    @classmethod
    def _dob(cls, v: date) -> date:
        return check_dob(v)

    @field_validator("email")
    @classmethod
    def _gmail(cls, v: str) -> str:
        v = v.strip()
        if not GMAIL_RE.match(v):
            raise ValueError("Enter a valid @gmail.com address.")
        return v.lower()


class StudentOut(BaseModel):
    id: str
    registration_id: str
    name: str
    email: str
    mobile: str | None
    dob: date
    year_label: str
    category: str | None
    father_name: str | None = None
    ssc_board: str | None = None
    hsc_board: str | None = None
    defence_quota: bool = False
    pwd_quota: bool = False
    ssc_score_mode: str = "percentage"
    hsc_score_mode: str = "percentage"
    ssc_total_marks: float | None = None
    hsc_total_marks: float | None = None
    cet_marks: float | None = None
    jee_marks: float | None = None
    counsellor: CounsellorRef
    status: StudentStatus
    status_changed_at: datetime
    created_at: datetime
    invite_expires_at: datetime | None = None
    invite_state: str | None = None  # active | opened | used | expired | revoked | none
    upload_url: str | None = None  # the student's /portal link; set when a link has just been made


class InviteSendOut(BaseModel):
    url: str
    email: str
    status: str  # sent | failed
    error: str | None = None


class StudentPage(BaseModel):
    items: list[StudentOut]
    total: int
    page: int
    page_size: int
    counts: dict[str, int]
    server_time: datetime


class InviteOut(ORM):
    id: str
    created_at: datetime
    expires_at: datetime
    opened_at: datetime | None
    used_at: datetime | None
    revoked_at: datetime | None
    state: str


class EmailOut(ORM):
    id: str
    kind: EmailKind
    to_address: str
    subject: str
    status: EmailStatus
    error: str | None
    created_at: datetime
    sent_at: datetime | None
    opened_at: datetime | None


class AuditOut(ORM):
    id: int
    actor_type: str
    actor_id: str | None
    actor_name: str | None = None
    action: str
    entity: str | None
    entity_id: str | None
    detail_json: dict | None
    ip: str | None
    at: datetime


class StudentDetail(BaseModel):
    student: StudentOut
    invites: list[InviteOut]
    emails: list[EmailOut]
    activity: list[AuditOut]


class BulkRowResult(BaseModel):
    row: int
    ok: bool
    errors: dict[str, str] = {}
    registration_id: str | None = None
    name: str | None = None
    email: str | None = None


class BulkResult(BaseModel):
    dry_run: bool
    total_rows: int
    valid_rows: int
    created: int
    rows: list[BulkRowResult]


# ── student portal ──
class InviteOpenOut(BaseModel):
    challenge: str
    email_hint: str
    name_hint: str


class OtpVerifyIn(BaseModel):
    challenge: str
    code: str = Field(min_length=6, max_length=6)


class OtpResendIn(BaseModel):
    challenge: str


class MeOut(BaseModel):
    registration_id: str
    name: str
    email: str
    mobile_hint: str
    dob: date
    year_label: str
    status: StudentStatus
    counsellor_name: str


# ── reference data ──
class YearOut(ORM):
    id: int
    label: str
    start_year: int
    is_active: bool
    student_count: int = 0


class YearIn(BaseModel):
    label: str

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        v = v.strip()
        m = re.fullmatch(r"(\d{4})-(\d{2})", v)
        if not m or int(m.group(2)) != (int(m.group(1)) + 1) % 100 or int(m.group(1)) < 2000:
            raise ValueError("Use the form 2027-28: a start year, then the last two digits of the next year.")
        return v


class CategoryOut(ORM):
    id: int
    code: str
    name: str
    is_reserved: bool


# ── documents (student portal + admin verification) ──
class DocOut(BaseModel):
    id: str
    doc_key: str
    label: str
    required: bool = True
    filename: str | None
    status: str  # uploaded | extracted | verified | mismatch | failed
    remarks: str | None
    quality_score: float | None
    quality_warning: str | None = None  # set when the scan is very blurry or unreadable
    uploaded_at: datetime
    admin_review_status: Literal["PENDING", "APPROVED", "REJECTED"] = "PENDING"
    rejection_reason: str | None = None  # the admin's query, shown to the student
    reviewed_at: datetime | None = None
    pages: int = 1  # only page 1 of a multi-page PDF is read
    locked: bool = False  # approved or verified: the student can no longer replace it
    shared_with_admin: bool = False
    extracted: dict | None = None
    matrix: list[dict] = []
    flags: list[str] = []


class ReviewIn(BaseModel):
    action: Literal["APPROVE", "REJECT"]
    query_reason: str | None = Field(default=None, max_length=1000, validate_default=True)
    counsellor_declaration_accepted: bool = False

    @field_validator("query_reason")
    @classmethod
    def _reason(cls, v: str | None, info) -> str | None:
        if info.data.get("action") != "REJECT":
            return None  # approving clears any earlier query
        if not (v or "").strip():
            raise ValueError("Enter the query or reason the student should see.")
        return v.strip()


class SlotOut(BaseModel):
    key: str
    label: str
    required: bool = True
    upload: DocOut | None


class PortalOut(BaseModel):
    name: str
    registration_id: str
    category: str | None
    ssc_board: str | None
    hsc_board: str | None
    overall_status: str
    slots: list[SlotOut]
    unshared: int = 0  # uploads the admin cannot see yet
    consent_accepted_at: datetime | None = None


class ShareIn(BaseModel):
    consent_accepted: bool


class ReviewStateOut(BaseModel):
    unshared: int
    counsellor_declaration_at: datetime | None = None

class UploadOut(DocOut):
    warning: str | None = None
