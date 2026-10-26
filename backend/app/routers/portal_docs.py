"""Student upload portal: /portal/{token} is both the upload page and the live status tracker.

The emailed link is the credential. With AV_DIRECT_PORTAL_ACCESS=false the student must also hold the
session cookie from the /s/{token} email-code sign-in.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..db import get_db
from ..deps import current_student
from ..documents import checklist, current_uploads, doc_out, overall_status, sync_student_status
from ..models import InviteToken, Student, StudentStatus, Upload
from ..precheck import ALLOWED, QualityError, analyse
from ..ratelimit import client_ip, limiter
from ..schemas import PortalOut, SlotOut, UploadOut
from ..security import sha256
from ..services import now, set_status

router = APIRouter(prefix="/portal/{token}", tags=["student portal"])


def portal_student(token: str, request: Request, db: Session = Depends(get_db)) -> tuple[Student, InviteToken]:
    limiter.hit(f"portal:ip:{client_ip(request)}", limit=120, window_s=300)
    inv = db.execute(select(InviteToken).where(InviteToken.token_hash == sha256(token))).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is not valid. Check that you opened the full link from the email.")
    if inv.revoked_at or inv.expires_at <= now():
        raise HTTPException(status.HTTP_410_GONE, "This link has expired or been replaced. Ask your counsellor to send a new link.")
    student = db.get(Student, inv.student_id)
    if not get_settings().direct_portal_access and current_student(request, db).id != student.id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Confirm the code we emailed you first.")
    return student, inv


def portal_view(s: Student, db: Session) -> PortalOut:
    ups = current_uploads(db, s.id)
    by_key = {u.doc_key: u for u in ups}
    return PortalOut(
        name=s.name, registration_id=s.registration_id, category=s.caste_category, board=s.board,
        overall_status=overall_status(s, ups),
        slots=[SlotOut(key=k, label=label, required=req, upload=doc_out(by_key[k], req) if k in by_key else None) for k, label, req in checklist(s)],
    )


@router.get("", response_model=PortalOut)
def portal(request: Request, ctx: tuple[Student, InviteToken] = Depends(portal_student), db: Session = Depends(get_db)):
    s, inv = ctx
    if inv.opened_at is None:
        inv.opened_at = now()
        if s.status == StudentStatus.invited:
            set_status(s, StudentStatus.link_opened)
        audit(db, request, action="invite.opened", actor_type="student", actor_id=s.id, entity="student", entity_id=s.id)
        db.commit()
    return portal_view(s, db)


@router.post("/upload/{doc_key}", response_model=UploadOut)
def upload(
    doc_key: str,
    request: Request,
    file: UploadFile = File(...),
    ctx: tuple[Student, InviteToken] = Depends(portal_student),
    db: Session = Depends(get_db),
):
    s, _ = ctx
    cfg = get_settings()
    required = {k: req for k, _, req in checklist(s)}
    if doc_key not in required:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This document is not on your checklist.")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF, JPG or PNG file.")
    data = file.file.read(cfg.max_upload_mb * 1024 * 1024 + 1)
    if len(data) > cfg.max_upload_mb * 1024 * 1024:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, f"The file is over {cfg.max_upload_mb} MB.")
    try:
        png, pages, blur, blurry, warning = analyse(data, ext)
    except QualityError as e:
        raise HTTPException(422, str(e))
    if blurry:
        warning = "This scan is very blurry. It was saved, but a sharper copy will verify better."

    key = f"{s.id}/{uuid.uuid4()}{ext}"
    path = Path(cfg.upload_dir) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if png:
        path.with_name(path.name + ".png").write_bytes(png)

    for old in db.execute(select(Upload).where(Upload.student_id == s.id, Upload.doc_key == doc_key, Upload.is_current.is_(True))).scalars():
        old.is_current = False
    up = Upload(
        student_id=s.id, doc_key=doc_key, file_key=key, filename=(file.filename or "")[:255], content_type=ALLOWED[ext],
        pages=pages, quality_score=blur, is_blurry=blurry, remarks=None if blurry else warning,
    )
    db.add(up)
    db.flush()
    if s.status in (StudentStatus.invited, StudentStatus.link_opened):
        set_status(s, StudentStatus.uploading)
    sync_student_status(s, current_uploads(db, s.id))  # the rejected file is no longer current, so a pending query is cleared
    audit(db, request, action="document.uploaded", actor_type="student", actor_id=s.id, entity="student", entity_id=s.id,
          detail={"doc_key": doc_key, "blur": blur, "very_blurry": blurry})
    db.commit()
    return UploadOut(**doc_out(up, required[doc_key]).model_dump(), warning=warning)
