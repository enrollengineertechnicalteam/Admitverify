"""Read-only master data needed in Sprint 1 (admission years, categories, document catalogue).

Full CRUD for configuration screens arrives in Sprint 2; the tables are already in schema v1.
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from .. import requirements
from ..audit import audit
from ..documents import LABELS
from ..db import get_db
from ..deps import current_user, require_super_admin
from ..models import AdmissionYear, AppUser, AuditLog, Category, CategoryRequirement, DocumentType, FieldRequirement, RegistrationCounter, Rule, Student
from ..schemas import AuditOut, CategoryOut, YearIn, YearOut

router = APIRouter(tags=["reference"])


def _year_out(y: AdmissionYear, students: int) -> YearOut:
    return YearOut(id=y.id, label=y.label, start_year=y.start_year, is_active=y.is_active, student_count=students)


class RequirementItem(BaseModel):
    key: str
    label: str
    required: bool
    default: bool


class RequirementsOut(BaseModel):
    fields: list[RequirementItem]
    documents: list[RequirementItem]


class RequirementsIn(BaseModel):
    items: dict[str, bool]


def _requirements(db: Session) -> RequirementsOut:
    ov = requirements.overrides(db)
    return RequirementsOut(
        fields=[RequirementItem(key=k, label=label, required=ov.get(k, default), default=default) for k, (label, default, _) in requirements.FIELDS.items()],
        documents=[RequirementItem(key=f"doc.{k}", label=LABELS[k], required=ov.get(f"doc.{k}", default), default=default) for k, default in requirements.DOCS.items()],
    )


@router.get("/requirements", response_model=RequirementsOut)
def get_requirements(_: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """Which registration fields and document slots are mandatory. Everyone signed in reads it (the form needs it)."""
    return _requirements(db)


@router.put("/requirements", response_model=RequirementsOut)
def set_requirements(body: RequirementsIn, request: Request, actor: AppUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    if bad := [k for k in body.items if not requirements.valid_key(k)]:
        raise HTTPException(422, {"items": f"Unknown field or document: {', '.join(bad)}."})
    rows = {r.key: r for r in db.execute(select(FieldRequirement)).scalars()}
    for key, required in body.items.items():
        if key in rows:
            rows[key].required = required
        else:
            db.add(FieldRequirement(key=key, required=required))
    audit(db, request, action="requirements.updated", actor_type="user", actor_id=actor.id, entity="requirements", detail=body.items)
    db.commit()
    requirements.forget(db)
    return _requirements(db)


@router.get("/admission-years", response_model=list[YearOut])
def admission_years(_: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Student.year_id, func.count()).group_by(Student.year_id)).all())
    years = db.execute(select(AdmissionYear).order_by(AdmissionYear.start_year.desc())).scalars().all()
    return [_year_out(y, counts.get(y.id, 0)) for y in years]


@router.post("/admission-years", response_model=YearOut, status_code=201)
def add_admission_year(body: YearIn, request: Request, actor: AppUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    start = int(body.label[:4])
    if db.execute(select(AdmissionYear.id).where((AdmissionYear.label == body.label) | (AdmissionYear.start_year == start))).first():
        raise HTTPException(409, f"{body.label} already exists.")
    year = AdmissionYear(label=body.label, start_year=start, is_active=False)
    db.add(year)
    db.flush()
    audit(db, request, action="year.added", actor_type="user", actor_id=actor.id, entity="admission_year", entity_id=str(year.id), detail={"label": year.label})
    db.commit()
    return _year_out(year, 0)


@router.post("/admission-years/{year_id}/make-current", response_model=YearOut)
def make_year_current(year_id: int, request: Request, actor: AppUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    year = db.get(AdmissionYear, year_id)
    if year is None:
        raise HTTPException(404, "No such academic year.")
    for y in db.execute(select(AdmissionYear)).scalars():
        y.is_active = y.id == year.id
    audit(db, request, action="year.made_current", actor_type="user", actor_id=actor.id, entity="admission_year", entity_id=str(year.id), detail={"label": year.label})
    db.commit()
    count = db.execute(select(func.count()).select_from(Student).where(Student.year_id == year.id)).scalar_one()
    return _year_out(year, count)


@router.delete("/admission-years/{year_id}", status_code=204)
def delete_admission_year(year_id: int, request: Request, actor: AppUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    year = db.get(AdmissionYear, year_id)
    if year is None:
        raise HTTPException(404, "No such academic year.")
    students = db.execute(select(func.count()).select_from(Student).where(Student.year_id == year.id)).scalar_one()
    if students:
        raise HTTPException(409, f"{students} student{'s are' if students != 1 else ' is'} registered in {year.label}, so it cannot be deleted.")
    if year.is_active:
        raise HTTPException(409, f"{year.label} is the current academic year, so it cannot be deleted.")
    configured = sum(db.execute(select(func.count()).select_from(m).where(m.year_id == year.id)).scalar_one() for m in (CategoryRequirement, Rule))
    if configured:
        raise HTTPException(409, f"{year.label} has document requirements and rules configured, so it cannot be deleted.")
    db.query(RegistrationCounter).filter(RegistrationCounter.start_year == year.start_year).delete()
    db.delete(year)
    audit(db, request, action="year.deleted", actor_type="user", actor_id=actor.id, entity="admission_year", entity_id=str(year_id), detail={"label": year.label})
    db.commit()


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
