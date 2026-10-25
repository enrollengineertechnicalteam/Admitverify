"""Checklist, stored files and the document view shared by the student portal and the admin pages."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Student, StudentStatus, Upload
from .schemas import DocOut
from .services import set_status

BLURRY_WARNING = "The document is very blurry, Try manualy verifying"

LABELS = {
    "ssc": "SSC Marksheet",
    "hsc": "HSC Marksheet",
    "lc": "Leaving / Transfer Certificate (LC)",
    "cet_jee": "CET / JEE Scorecard",
    "caste": "Caste Certificate",
    "caste_validity": "Caste Validity Certificate",
    "defence": "Defence Certificate",
    "pwd": "PWD Certificate",
}


def checklist(s: Student) -> list[tuple[str, str]]:
    keys = ["ssc", "hsc", "lc"]
    if s.cet_marks is not None or s.jee_marks is not None:
        keys.append("cet_jee")
    if s.caste_category and s.caste_category != "General":
        keys += ["caste", "caste_validity"]
    if s.defence_quota:
        keys.append("defence")
    if s.pwd_quota:
        keys.append("pwd")
    return [(k, LABELS[k]) for k in keys]


def current_uploads(db: Session, student_id: str) -> list[Upload]:
    return list(db.execute(
        select(Upload).where(Upload.student_id == student_id, Upload.is_current.is_(True), Upload.doc_key.is_not(None))
        .order_by(Upload.uploaded_at)
    ).scalars())


def file_path(up: Upload) -> Path:
    return Path(get_settings().upload_dir) / up.file_key


def image_path(up: Upload) -> Path:
    """The file the AI extractor and the preview read: the page-1 render for a PDF, else the upload itself."""
    p = file_path(up)
    return p.with_name(p.name + ".png") if p.suffix == ".pdf" else p


def image_mime(up: Upload) -> str:
    return "image/png" if up.content_type == "application/pdf" else up.content_type


def doc_out(up: Upload) -> DocOut:
    v = up.verify_json or {}
    return DocOut(
        id=up.id, doc_key=up.doc_key, label=LABELS[up.doc_key], filename=up.filename, status=up.status,
        remarks=up.remarks, quality_score=up.quality_score, uploaded_at=up.uploaded_at,
        quality_warning=BLURRY_WARNING if up.is_blurry else None,
        admin_review_status=up.admin_review_status, rejection_reason=up.rejection_reason, reviewed_at=up.reviewed_at,
        extracted=up.extracted_json, matrix=v.get("rows", []), flags=v.get("flags", []),
    )


def effective_state(u: Upload) -> str:
    """A manual decision overrides whatever the AI and the rules found."""
    return {"APPROVED": "verified", "REJECTED": "rejected"}.get(u.admin_review_status, u.status)


def overall_status(s: Student, uploads: list[Upload]) -> str:
    by_key = {u.doc_key: u for u in uploads}
    states = [effective_state(by_key[k]) for k, _ in checklist(s) if k in by_key]
    if not states:
        return "Awaiting uploads"
    if "rejected" in states:
        return "Action Required / Query Raised"
    if "mismatch" in states or "failed" in states:
        return "Mismatch Found"
    if len(states) == len(checklist(s)) and all(x == "verified" for x in states):
        return "Verified (Pass)"
    return "AI Extracted" if all(x in ("extracted", "verified") for x in states) else "Uploaded"


def sync_student_status(s: Student, uploads: list[Upload]) -> None:
    """A rejected document puts the student at 'needs re-upload'; once none is left rejected they go back to uploading."""
    if any(u.admin_review_status == "REJECTED" for u in uploads):
        set_status(s, StudentStatus.needs_reupload)
    elif s.status == StudentStatus.needs_reupload:
        set_status(s, StudentStatus.uploading)
