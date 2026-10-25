"""Checklist, stored files and the document view shared by the student portal and the admin pages."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Student, Upload
from .schemas import DocOut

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
    """The file Gemini and the preview read: the page-1 render for a PDF, else the upload itself."""
    p = file_path(up)
    return p.with_name(p.name + ".png") if p.suffix == ".pdf" else p


def image_mime(up: Upload) -> str:
    return "image/png" if up.content_type == "application/pdf" else up.content_type


def doc_out(up: Upload) -> DocOut:
    v = up.verify_json or {}
    return DocOut(
        id=up.id, doc_key=up.doc_key, label=LABELS[up.doc_key], filename=up.filename, status=up.status,
        remarks=up.remarks, quality_score=up.quality_score, uploaded_at=up.uploaded_at,
        extracted=up.extracted_json, matrix=v.get("rows", []), flags=v.get("flags", []),
    )


def overall_status(s: Student, uploads: list[Upload]) -> str:
    by_key = {u.doc_key: u for u in uploads}
    states = [by_key[k].status for k, _ in checklist(s) if k in by_key]
    if not states:
        return "Awaiting uploads"
    if "mismatch" in states or "failed" in states:
        return "Mismatch Found"
    if len(states) == len(checklist(s)) and all(x == "verified" for x in states):
        return "Verified (Pass)"
    return "AI Extracted" if all(x in ("extracted", "verified") for x in states) else "Uploaded"
