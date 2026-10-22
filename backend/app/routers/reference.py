"""Read-only master data needed in Sprint 1 (admission years, categories, document catalogue).

Full CRUD for configuration screens arrives in Sprint 2; the tables are already in schema v1.
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..db import get_db
from ..deps import current_user, require_super_admin
from ..models import AdmissionYear, AppUser, AuditLog, Category, DocumentType
from ..schemas import AuditOut, CategoryOut, YearOut

router = APIRouter(tags=["reference"])


@router.get("/admission-years", response_model=list[YearOut])
def admission_years(_: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    return db.execute(select(AdmissionYear).order_by(AdmissionYear.start_year.desc())).scalars().all()


@router.get("/categories", response_model=list[CategoryOut])
def categories(_: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    return db.execute(select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order)).scalars().all()


class VariantOut(BaseModel):
    id: int
    name: str
    is_default: bool
    language_note: str | None


class DocTypeOut(BaseModel):
    id: int
    code: str
    name: str
    allows_multi_page: bool
    variants: list[VariantOut]


@router.get("/document-types", response_model=list[DocTypeOut])
def document_types(_: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        select(DocumentType).options(selectinload(DocumentType.variants)).order_by(DocumentType.sort_order)
    ).scalars().all()
    return [
        DocTypeOut(
            id=d.id, code=d.code, name=d.name, allows_multi_page=d.allows_multi_page,
            variants=[VariantOut(id=v.id, name=v.name, is_default=v.is_default, language_note=v.language_note) for v in d.variants],
        )
        for d in rows
    ]


@router.get("/audit", response_model=list[AuditOut])
def audit_search(
    entity: str | None = None,
    entity_id: str | None = None,
    actor: str | None = None,
    action: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    user: AppUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Super admin sees everything; a counsellor sees only their own actions (section 4)."""
    q = select(AuditLog, AppUser.name).outerjoin(AppUser, AppUser.id == AuditLog.actor_id)
    if user.role.value != "super_admin":
        q = q.where(AuditLog.actor_type == "user", AuditLog.actor_id == user.id)
    elif actor:
        q = q.where(AuditLog.actor_id == actor)
    if entity:
        q = q.where(AuditLog.entity == entity)
    if entity_id:
        q = q.where(AuditLog.entity_id == entity_id)
    if action:
        q = q.where(AuditLog.action.like(f"{action}%"))
    out = []
    for row, name in db.execute(q.order_by(AuditLog.at.desc()).limit(limit)).all():
        item = AuditOut.model_validate(row)
        item.actor_name = name
        out.append(item)
    return out
