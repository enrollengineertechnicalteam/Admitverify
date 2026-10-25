"""Admin side of the document pipeline: preview, Button A (Gemini extraction), Button B (rule check), copy link."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .. import gemini, verify
from ..audit import audit
from ..db import get_db
from ..deps import current_user
from ..documents import current_uploads, doc_out, image_mime, image_path
from ..models import AppUser, Student, Upload
from ..schemas import DocOut
from ..security import invite_token_for
from ..services import invite_state, latest_invite, portal_link
from .students import _load

router = APIRouter(prefix="/admin/students/{student_id}", tags=["verification"])


def _targets(db: Session, s: Student, upload_id: str | None) -> list[Upload]:
    ups = current_uploads(db, s.id)
    if upload_id:
        ups = [u for u in ups if u.id == upload_id]
    if not ups:
        raise HTTPException(409, "No documents to process. The student has not uploaded any yet." if not upload_id else "No such document.")
    return ups


@router.get("/documents", response_model=list[DocOut])
def documents(student_id: str, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    return [doc_out(u) for u in current_uploads(db, _load(db, student_id, actor).id)]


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
    if not up or up.student_id != s.id or not image_path(up).exists():
        raise HTTPException(404, "No such document.")
    return FileResponse(image_path(up), media_type=image_mime(up), headers={"Content-Disposition": "inline"})


@router.post("/extract-gemini", response_model=list[DocOut])
def extract_gemini(student_id: str, request: Request, upload_id: str | None = None, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    for up in _targets(db, s, upload_id):
        try:
            ex = gemini.extract(image_path(up).read_bytes(), image_mime(up))
        except gemini.GeminiNotConfigured as e:
            raise HTTPException(503, str(e))
        except Exception as e:  # noqa: BLE001 — API/parse errors are recorded on the document
            up.status, up.remarks = "failed", f"Gemini extraction failed: {e}"[:500]
            continue
        up.extracted_json, up.verify_json, up.status, up.remarks = ex.model_dump(), None, "extracted", None
    audit(db, request, action="document.extracted", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id,
          detail={"upload_id": upload_id})
    db.commit()
    return [doc_out(u) for u in current_uploads(db, s.id)]


@router.post("/verify-rules", response_model=list[DocOut])
def verify_rules(student_id: str, request: Request, upload_id: str | None = None, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    all_ups = current_uploads(db, s.id)
    docs = {u.doc_key: u.extracted_json for u in all_ups if u.extracted_json}
    if not docs:
        raise HTTPException(409, "Run Gemini extraction first.")
    # The cross-document check needs every extracted document, but only the requested ones are updated.
    results = verify.run_rules(
        {
            "name": s.name, "father_name": s.father_name, "dob": s.dob, "board": s.board, "category": s.caste_category,
            "ssc_total_marks": s.ssc_total_marks, "hsc_total_marks": s.hsc_total_marks, "cet_marks": s.cet_marks, "jee_marks": s.jee_marks,
        },
        docs,
    )
    for up in _targets(db, s, upload_id):
        res = results.get(up.doc_key)
        if res is None:
            continue
        up.verify_json = {"rows": res["rows"], "flags": res["flags"]}
        up.status, up.remarks = ("verified", None) if res["ok"] else ("mismatch", verify.remarks(res))
    audit(db, request, action="document.verified", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id,
          detail={"upload_id": upload_id})
    db.commit()
    return [doc_out(u) for u in all_ups]
