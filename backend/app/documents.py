"""Checklist, stored files and the document view shared by the student portal and the admin pages."""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from .config import get_settings
from .models import Student, StudentStatus, Upload
from .precheck import RENDER_DPI
from .requirements import overrides
from .schemas import DocOut, SlotOut
from .services import set_status

BLURRY_WARNING = "The document is very blurry, Try manualy verifying"

LABELS = {
    "mht_cet": "MHT-CET Marksheet",
    "jee": "JEE Marksheet",
    "ssc": "SSC Marksheet",
    "hsc": "HSC Marksheet",
    "lc": "Leaving Certificate",
    "caste": "Caste Certificate",
    "caste_validity": "Caste Validity Certificate",
    "ncl": "Non-Creamy Layer Certificate",
    "income": "Income Certificate",
    "domicile": "Domicile & Nationality Certificate",
    "gap": "Gap Certificate (If applicable)",
    "ews": "EWS Certificate",
    "defence": "Defence Quota Certificate",
    "pwd": "PWD / Disability Certificate",
}

# The Maharashtra after-12th document matrix: which category needs which certificate.
CASTE_CATEGORIES = {"SC", "ST", "VJ", "NT", "NT-B", "NT-C", "NT-D", "VJNT", "OBC", "SEBC", "SBC"}
NCL_CATEGORIES = CASTE_CATEGORIES - {"SC", "ST"}


def checklist(s: Student) -> list[tuple[str, str, bool]]:
    """(key, label, required) for what this student has to upload, from their category and quotas.
    Open/General students need no caste, validity, non-creamy-layer or EWS certificate."""
    cat = s.caste_category
    slots = [("mht_cet", True), ("jee", s.jee_marks is not None), ("ssc", True), ("hsc", True), ("lc", True)]
    if cat in CASTE_CATEGORIES:
        slots += [("caste", True), ("caste_validity", True)]
    if cat in NCL_CATEGORIES:
        slots.append(("ncl", True))
    slots += [("income", True), ("domicile", True), ("gap", False)]
    if cat == "EWS":
        slots.append(("ews", True))
    if s.defence_quota:
        slots.append(("defence", True))
    if s.pwd_quota:
        slots.append(("pwd", True))
    db = object_session(s)
    ov = overrides(db) if db is not None else {}
    return [(k, LABELS[k], ov.get(f"doc.{k}", required)) for k, required in slots]


def current_uploads(db: Session, student_id: str, shared_only: bool = False) -> list[Upload]:
    """shared_only is what admins get: drafts the student has not shared yet stay hidden."""
    q = select(Upload).where(Upload.student_id == student_id, Upload.is_current.is_(True), Upload.doc_key.is_not(None))
    if shared_only:
        q = q.where(Upload.shared_with_admin.is_(True))
    return list(db.execute(q.order_by(Upload.uploaded_at)).scalars())


def ensure_upload_file(up: Upload) -> Path:
    """The upload's path on disk. If the container restarted and wiped the disk, the file (and a PDF's page-1 render) is
    written back from the copy kept in the database. A file that is gone from both places simply does not exist."""
    p = Path(get_settings().upload_dir) / up.file_key
    if not p.exists() and up.file_bytes:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(up.file_bytes)
    png = p.with_name(p.name + ".png")
    if p.suffix == ".pdf" and p.exists() and not png.exists():
        try:
            with pymupdf.open(p) as src:
                png.write_bytes(src[0].get_pixmap(dpi=RENDER_DPI).tobytes("png"))
        except Exception:  # noqa: BLE001 — the preview then reports the file as missing
            pass
    return p


def file_path(up: Upload) -> Path:
    return ensure_upload_file(up)


def backfill_file_bytes(db: Session) -> int:
    """Store the bytes of files that exist only on disk (uploads made before the column was added)."""
    n = 0
    for up in db.execute(select(Upload).where(Upload.file_bytes.is_(None))).scalars():
        p = Path(get_settings().upload_dir) / up.file_key
        if p.exists():
            up.file_bytes = p.read_bytes()
            n += 1
    db.commit()
    return n


def image_path(up: Upload) -> Path:
    """The file the AI extractor and the preview read: the page-1 render for a PDF, else the upload itself."""
    p = file_path(up)
    return p.with_name(p.name + ".png") if p.suffix == ".pdf" else p


def image_mime(up: Upload) -> str:
    return "image/png" if up.content_type == "application/pdf" else up.content_type


STUDENT_FAILED = "We could not read this document automatically. Our team will check it by hand."


def doc_out(up: Upload, required: bool = True, student_view: bool = False) -> DocOut:
    """The student view carries no AI fields, rule matrix or technical error text; only what the student needs to act on."""
    v = up.verify_json or {}
    remarks = up.remarks
    if student_view:
        remarks = STUDENT_FAILED if up.status == "failed" else (remarks if up.status == "uploaded" else None)
    return DocOut(
        id=up.id, doc_key=up.doc_key, label=LABELS.get(up.doc_key, up.doc_key), required=required, filename=up.filename, status=up.status,
        remarks=remarks, quality_score=up.quality_score, uploaded_at=up.uploaded_at,
        quality_warning=BLURRY_WARNING if up.is_blurry else None,
        admin_review_status=up.admin_review_status, rejection_reason=up.rejection_reason, reviewed_at=up.reviewed_at,
        pages=up.pages or 1, shared_with_admin=up.shared_with_admin, locked=effective_state(up) == "verified",
        extracted=None if student_view else up.extracted_json,
        matrix=[] if student_view else v.get("rows", []), flags=[] if student_view else v.get("flags", []),
    )


def effective_state(u: Upload) -> str:
    """A manual decision overrides whatever the AI and the rules found."""
    return {"APPROVED": "verified", "REJECTED": "rejected"}.get(u.admin_review_status, u.status)


def docs_out(s: Student, uploads: list[Upload]) -> list[DocOut]:
    required = {k for k, _, r in checklist(s) if r}
    return [doc_out(u, u.doc_key in required) for u in uploads]


def slots_out(s: Student, uploads: list[Upload], student_view: bool = False) -> list[SlotOut]:
    """Every document this student has to (or may) upload, with the current upload if there is one."""
    by_key = {u.doc_key: u for u in uploads}
    return [SlotOut(key=k, label=label, required=req, upload=doc_out(by_key[k], req, student_view) if k in by_key else None) for k, label, req in checklist(s)]


def overall_status(s: Student, uploads: list[Upload]) -> str:
    """Judged on the mandatory documents only; an optional one never blocks "Verified (Pass)"."""
    by_key = {u.doc_key: u for u in uploads}
    slots = checklist(s)
    uploaded = [effective_state(by_key[k]) for k, _, _ in slots if k in by_key]
    mandatory = [effective_state(by_key[k]) for k, _, r in slots if r and k in by_key]
    if not uploaded:
        return "Awaiting uploads"
    if "rejected" in uploaded:  # a query the admin raised matters even on an optional document
        return "Action Required / Query Raised"
    if "mismatch" in mandatory or "failed" in mandatory:
        return "Mismatch Found"
    if len(mandatory) == sum(1 for _, _, r in slots if r) and all(x == "verified" for x in mandatory):
        return "Verified (Pass)"
    return "AI Extracted" if mandatory and all(x in ("extracted", "verified") for x in mandatory) else "Uploaded"


def sync_student_status(s: Student, uploads: list[Upload]) -> None:
    """A rejected document puts the student at 'needs re-upload'; once none is left rejected they go back to uploading.
    Every required document uploaded makes it 'submitted'; every one approved or verified makes it 'reviewed'."""
    if any(u.admin_review_status == "REJECTED" for u in uploads):
        set_status(s, StudentStatus.needs_reupload)
        return
    if s.status == StudentStatus.needs_reupload:
        set_status(s, StudentStatus.uploading)
    if s.status not in (StudentStatus.invited, StudentStatus.link_opened, StudentStatus.uploading, StudentStatus.submitted, StudentStatus.reviewed):
        return
    by_key = {u.doc_key: u for u in uploads}
    required = [k for k, _, r in checklist(s) if r]
    if not required or any(k not in by_key for k in required):
        return
    done = all(effective_state(by_key[k]) == "verified" for k in required)
    set_status(s, StudentStatus.reviewed if done else StudentStatus.submitted)


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]+", "_", text).strip("_") or "document"


def download_name(s: Student, up: Upload) -> str:
    """{Student_Name}_{Document_Type}.{original extension}"""
    return f"{safe_name(s.name)}_{safe_name(LABELS.get(up.doc_key, up.doc_key))}{Path(up.file_key).suffix}"


def merged_pdf(s: Student, uploads: list[Upload]) -> bytes | None:
    """Every current upload in checklist order as one PDF: PDFs are appended page by page, images become A4 pages.
    Each document starts with a small title line and a bookmark. None when nothing could be added."""
    order = {k: i for i, (k, _, _) in enumerate(checklist(s))}
    out = pymupdf.open()
    toc = []
    for u in sorted(uploads, key=lambda u: order.get(u.doc_key, 99)):
        label, start = LABELS.get(u.doc_key, u.doc_key), out.page_count
        try:
            if u.content_type == "application/pdf":
                with pymupdf.open(file_path(u)) as src:
                    out.insert_pdf(src)
            else:
                out.new_page(width=595, height=842).insert_image(pymupdf.Rect(28, 40, 567, 814), filename=str(file_path(u)))
        except Exception:  # noqa: BLE001 — an unreadable stored file is left out rather than failing the whole bundle
            while out.page_count > start:
                out.delete_page(-1)
            continue
        out[start].insert_text((24, 18), f"{label} - {s.registration_id}", fontsize=9, color=(0.35, 0.35, 0.35))
        toc.append([1, label, start + 1])
    if not toc:
        return None
    out.set_toc(toc)
    return out.tobytes()
