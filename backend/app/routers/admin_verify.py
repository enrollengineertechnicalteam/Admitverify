"""Admin side of the document pipeline: preview, Button 1 (AI extraction), Button B (rule check), copy link."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import verify, vision
from ..audit import audit
from ..db import get_db
from ..deps import current_user
from ..documents import checklist, current_uploads, docs_out, effective_state, download_name, file_path, image_mime, image_path, merged_pdf, overall_status, safe_name, slots_out, sync_student_status
from ..models import AppUser, Student, Upload
from ..schemas import DocOut, InviteSendOut, ReviewIn, ReviewStateOut, SlotOut
from ..security import invite_token_for
from ..services import invite_state, latest_invite, now, portal_link, send_invite_now
from .students import _load

log = logging.getLogger(__name__)
router = APIRouter(prefix="/admin/students/{student_id}", tags=["verification"])


def _targets(db: Session, s: Student, upload_id: str | None) -> list[Upload]:
    ups = current_uploads(db, s.id, shared_only=True)
    if upload_id:
        ups = [u for u in ups if u.id == upload_id]
    if not ups:
        raise HTTPException(409, "No documents to process. The student has not uploaded any yet." if not upload_id else "No such document.")
    return ups


@router.get("/documents", response_model=list[DocOut])
def documents(student_id: str, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    return docs_out(s, current_uploads(db, s.id, shared_only=True))


@router.get("/review-state", response_model=ReviewStateOut)
def review_state(student_id: str, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    unshared = sum(1 for u in current_uploads(db, s.id) if not u.shared_with_admin)
    return ReviewStateOut(unshared=unshared, counsellor_declaration_at=s.counsellor_declaration_at)


@router.get("/checklist", response_model=list[SlotOut])
def checklist_status(student_id: str, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """What this student's category and quotas require, and which of it is uploaded yet."""
    s = _load(db, student_id, actor)
    return slots_out(s, current_uploads(db, s.id, shared_only=True))


@router.post("/send-invite", response_model=InviteSendOut)
def send_invite(student_id: str, request: Request, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """Email the student their /portal upload link now, and report whether it went out."""
    s = _load(db, student_id, actor)
    url, msg = send_invite_now(db, request, s, actor)
    return InviteSendOut(url=url, email=msg.to_address, status=msg.status.value, error=msg.error)


@router.get("/upload-link")
def upload_link(student_id: str, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    inv = latest_invite(db, s.id)
    if inv is None or invite_state(inv) in ("revoked", "expired"):
        raise HTTPException(409, "There is no live link. Send a new invite first.")
    return {"url": portal_link(invite_token_for(inv.id)[0])}


@router.get("/documents/{upload_id}/file")
def document_file(student_id: str, upload_id: str, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """The image to preview: page 1 for a PDF, the upload itself for JPG/PNG."""
    s = _load(db, student_id, actor)
    up = db.get(Upload, upload_id)
    if not up or up.student_id != s.id or not up.shared_with_admin or not image_path(up).exists():
        raise HTTPException(404, "No such document.")
    return FileResponse(image_path(up), media_type=image_mime(up), headers={"Content-Disposition": "inline"})


@router.get("/documents/{upload_id}/download")
def document_download(student_id: str, upload_id: str, request: Request, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """The original file as uploaded, named {Student_Name}_{Document_Type}.ext."""
    s = _load(db, student_id, actor)
    up = db.get(Upload, upload_id)
    if not up or up.student_id != s.id or not up.shared_with_admin or not file_path(up).exists():
        raise HTTPException(404, "No such document.")
    audit(db, request, action="document.downloaded", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id, detail={"upload_id": up.id, "doc_key": up.doc_key})
    db.commit()
    return FileResponse(file_path(up), media_type=up.content_type, filename=download_name(s, up))


@router.get("/uploads/download-all-pdf")
def download_all_pdf(student_id: str, request: Request, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    data = merged_pdf(s, current_uploads(db, s.id, shared_only=True))
    if data is None:
        raise HTTPException(404, "There are no documents to download yet.")
    audit(db, request, action="document.downloaded_all", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id)
    db.commit()
    name = f"{safe_name(s.name)}_{safe_name(s.registration_id)}_All_Documents.pdf"
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/extract-ai", response_model=list[DocOut])
@router.post("/extract-gemini", response_model=list[DocOut], include_in_schema=False)  # old name, kept so existing callers keep working
def extract_ai(student_id: str, request: Request, upload_id: str | None = None, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    for i, up in enumerate(_targets(db, s, upload_id)):
        if i:
            vision._sleep(vision.CALL_GAP_S)  # spread a bulk run out so the API's rate limit is not hit
        try:
            ex = vision.extract(image_path(up).read_bytes(), image_mime(up), up.doc_key)
        except vision.VisionNotConfigured as e:
            raise HTTPException(503, str(e))
        except vision.VisionError as e:
            up.status, up.remarks = "failed", f"AI extraction failed: {e}"[:500]
            continue
        except Exception:  # noqa: BLE001 — parse/file errors are logged, only a generic note is stored
            log.exception("extraction failed for upload %s", up.id)
            up.status, up.remarks = "failed", "AI extraction failed: the answer could not be read. Try again or review by hand."
            continue
        up.extracted_json, up.verify_json, up.status, up.remarks = ex.model_dump(), None, "extracted", None
        up.is_blurry = up.is_blurry or vision.looks_unreadable(ex)
    audit(db, request, action="document.extracted", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id,
          detail={"upload_id": upload_id})
    db.commit()
    return docs_out(s, current_uploads(db, s.id, shared_only=True))


@router.post("/verify-rules", response_model=list[DocOut])
def verify_rules(student_id: str, request: Request, upload_id: str | None = None, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    all_ups = current_uploads(db, s.id, shared_only=True)
    docs = {u.doc_key: u.extracted_json for u in all_ups if u.extracted_json}
    if not docs:
        raise HTTPException(409, "Run AI extraction first.")
    # The cross-document check needs every extracted document, but only the requested ones are updated.
    results = verify.run_rules(
        {
            "name": s.name, "father_name": s.father_name, "dob": s.dob, "ssc_board": s.ssc_board, "hsc_board": s.hsc_board, "category": s.caste_category,
            "ssc_total_marks": s.ssc_total_marks, "hsc_total_marks": s.hsc_total_marks, "hsc_score_mode": s.hsc_score_mode, "cet_marks": s.cet_marks, "jee_marks": s.jee_marks,
        },
        docs,
    )
    for up in _targets(db, s, upload_id):
        res = results.get(up.doc_key)
        if res is None:
            continue
        up.verify_json = {"rows": res["rows"], "flags": res["flags"]}
        borderline = [r["label"] for r in res["rows"] if r["status"] == "FUZZY_MATCH"]
        if not res["ok"]:
            up.status, up.remarks = "mismatch", verify.remarks(res)
        elif borderline:  # close but not exact: an admin approves it by hand
            up.status, up.remarks = "extracted", "Needs admin review (partial match): " + ", ".join(borderline) + "."
        else:
            up.status, up.remarks = "verified", None
    sync_student_status(s, all_ups)
    audit(db, request, action="document.verified", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id,
          detail={"upload_id": upload_id})
    db.commit()
    return docs_out(s, all_ups)


@router.post("/uploads/{upload_id}/review", response_model=list[DocOut])
def review_document(student_id: str, upload_id: str, body: ReviewIn, request: Request, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """Manual decision. Approve works on any document, including one the AI or the rules flagged or an admin rejected earlier."""
    s = _load(db, student_id, actor)
    up = db.get(Upload, upload_id)
    if not up or up.student_id != s.id or not up.shared_with_admin or not up.is_current or not up.doc_key:
        raise HTTPException(404, "No such document.")
    approve = body.action == "APPROVE"
    ups = current_uploads(db, s.id, shared_only=True)
    if approve and not (body.counsellor_declaration_accepted or s.counsellor_declaration_at):
        by_key = {u.doc_key: u for u in ups}
        required = [k for k, _, r in checklist(s) if r]
        if up.doc_key in required and all(k == up.doc_key or (k in by_key and effective_state(by_key[k]) == "verified") for k in required):
            raise HTTPException(400, "Please check the declaration box above to confirm manual verification before approving the final document.")
    if approve and body.counsellor_declaration_accepted and not s.counsellor_declaration_at:
        s.counsellor_declaration_at = now()
        audit(db, request, action="admin.verification_declaration_accepted", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id)
    up.admin_review_status = "APPROVED" if approve else "REJECTED"
    up.rejection_reason = None if approve else body.query_reason
    up.reviewed_at, up.reviewed_by_id = now(), actor.id
    sync_student_status(s, ups)
    audit(db, request, action="document.approved" if approve else "document.rejected", actor_type="user", actor_id=actor.id,
          entity="student", entity_id=s.id,
          detail={"upload_id": up.id, "doc_key": up.doc_key, "reason": up.rejection_reason, "overall": overall_status(s, ups)})
    db.commit()
    return docs_out(s, ups)
