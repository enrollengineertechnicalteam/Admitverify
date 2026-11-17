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
from ..documents import checklist, current_uploads, doc_out, effective_state, overall_status, slots_out, sync_student_status
from ..models import InviteToken, Student, StudentStatus, Upload
from ..precheck import ALLOWED, QualityError, analyse
from ..ratelimit import client_ip, limiter
from ..schemas import PortalOut, ShareIn, UploadOut
from ..security import sha256
from ..services import now, set_status

router = APIRouter(prefix="/portal/{token}", tags=["student portal"])


def portal_student(token: str, request: Request, db: Session = Depends(get_db)) -> tuple[Student, InviteToken]:
    inv = db.execute(select(InviteToken).where(InviteToken.token_hash == sha256(token))).scalar_one_or_none()
    if inv is None:
        limiter.hit(f"portal:bad:{client_ip(request)}", limit=30, window_s=300)  # guessing links is limited per IP
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is not valid. Check that you opened the full link from the email.")
    if inv.revoked_at or inv.expires_at <= now():
        raise HTTPException(status.HTTP_410_GONE, "This link has expired or been replaced. Ask your counsellor to send a new link.")
    # Limits are per link, so one college Wi-Fi address does not share a budget and the 5-second status polling has its own.
    if request.method == "GET":
        limiter.hit(f"portal:get:{inv.id}", limit=600, window_s=300)
    else:
        limiter.hit(f"portal:write:{inv.id}", limit=120, window_s=300)
    student = db.get(Student, inv.student_id)
    if not get_settings().direct_portal_access and current_student(request, db).id != student.id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Confirm the code we emailed you first.")
    return student, inv


def portal_view(s: Student, db: Session) -> PortalOut:
    ups = current_uploads(db, s.id)
    return PortalOut(
        name=s.name, registration_id=s.registration_id, category=s.caste_category, ssc_board=s.ssc_board, hsc_board=s.hsc_board,
        overall_status=overall_status(s, ups), slots=slots_out(s, ups, student_view=True),
        unshared=sum(1 for u in ups if not u.shared_with_admin), consent_accepted_at=s.consent_accepted_at,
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


@router.post("/share-documents", response_model=PortalOut)
def share_documents(body: ShareIn, request: Request, ctx: tuple[Student, InviteToken] = Depends(portal_student), db: Session = Depends(get_db)):
    """The student's declaration: only after this do admins see the uploads."""
    s, _ = ctx
    if not body.consent_accepted:
        raise HTTPException(422, "Please check the declaration box above before sharing your documents.")
    ups = current_uploads(db, s.id)
    if not ups:
        raise HTTPException(status.HTTP_409_CONFLICT, "Upload at least one document first.")
    for u in ups:
        u.shared_with_admin = True
    s.consent_accepted_at = now()
    sync_student_status(s, ups)  # all required shared: reviewed/submitted as usual
    if s.status in (StudentStatus.invited, StudentStatus.link_opened, StudentStatus.uploading):
        set_status(s, StudentStatus.submitted)  # sharing is the student's submission, even before every document is in
    audit(db, request, action="student.documents_shared", actor_type="student", actor_id=s.id, entity="student", entity_id=s.id,
          detail={"uploads": len(ups)})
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
    current = db.execute(select(Upload).where(Upload.student_id == s.id, Upload.doc_key == doc_key, Upload.is_current.is_(True))).scalars().all()
    if any(effective_state(u) == "verified" for u in current):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This document has already been approved and locked")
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

    old_keys = [u.file_key for u in current]
    for old in current:
        old.is_current = False
        old.file_bytes = None  # the replaced file is deleted below, so its database copy goes too
    up = Upload(
        student_id=s.id, doc_key=doc_key, file_key=key, filename=(file.filename or "")[:255], content_type=ALLOWED[ext],
        pages=pages, quality_score=blur, is_blurry=blurry, remarks=None if blurry else warning, file_bytes=data,
    )
    db.add(up)
    db.flush()
    if s.status in (StudentStatus.invited, StudentStatus.link_opened):
        set_status(s, StudentStatus.uploading)
    sync_student_status(s, current_uploads(db, s.id, shared_only=True))  # the rejected file is no longer current, so a pending query is cleared
    if s.status == StudentStatus.submitted:  # the new file is an unshared draft, so the submission is open again
        set_status(s, StudentStatus.uploading)
    audit(db, request, action="document.uploaded", actor_type="student", actor_id=s.id, entity="student", entity_id=s.id,
          detail={"doc_key": doc_key, "blur": blur, "very_blurry": blurry})
    db.commit()
    for k in old_keys:  # the replaced file is no longer needed
        p = Path(cfg.upload_dir) / k
        p.unlink(missing_ok=True)
        p.with_name(p.name + ".png").unlink(missing_ok=True)
    return UploadOut(**doc_out(up, required[doc_key], student_view=True).model_dump(), warning=warning)
