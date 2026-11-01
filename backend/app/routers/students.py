"""Student registration, list, detail and invite links (FR-1.1 – FR-1.5, FR-6.1, FR-6.2)."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, time, timedelta, timezone

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import PlainTextResponse
from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from ..audit import audit
from ..db import get_db
from ..deps import can_see_student, current_user
from ..models import (
    AdmissionYear,
    AppUser,
    AuditLog,
    EmailMessage,
    InviteToken,
    Role,
    Student,
    StudentStatus,
)
from ..requirements import missing_fields
from ..schemas import (
    AuditOut,
    BulkResult,
    BulkRowResult,
    EmailOut,
    StudentDetail,
    StudentIn,
    StudentOut,
    StudentPage,
)
from ..services import (
    active_year,
    invite_out,
    issue_invite,
    latest_invite,
    next_registration_id,
    now,
    portal_link,
    status_counts,
    student_out,
)
from ..security import invite_token_for

router = APIRouter(prefix="/students", tags=["students"])

MAX_CSV_BYTES = 1_000_000
MAX_CSV_ROWS = 1000


# ───────────────────────── helpers ─────────────────────────

def _resolve_year(db: Session, year_id: int | None) -> AdmissionYear:
    year = db.get(AdmissionYear, year_id) if year_id else active_year(db)
    if not year:
        raise HTTPException(422, {"year_id": "No admission year is set up. Ask a super admin to add one."})
    return year


def _resolve_counsellor(db: Session, actor: AppUser, counsellor_id: str | None) -> AppUser:
    if actor.role != Role.super_admin:
        if counsellor_id and counsellor_id != actor.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, {"counsellor_id": "Counsellors can only register students for themselves."})
        return actor
    if not counsellor_id:
        return actor
    c = db.get(AppUser, counsellor_id)
    if not c or not c.is_active:
        raise HTTPException(422, {"counsellor_id": "Pick an active counsellor."})
    return c


def _duplicates(db: Session, email: str, mobile: str | None, exclude_id: str | None = None) -> dict[str, str]:
    """FR-1.5 — email and mobile (when given) must each be unique across all students."""
    errors: dict[str, str] = {}
    q = select(Student.email, Student.mobile, Student.registration_id).where(
        or_(Student.email == email, Student.mobile == mobile) if mobile else Student.email == email
    )
    if exclude_id:
        q = q.where(Student.id != exclude_id)
    for e, m, reg in db.execute(q):
        if e == email:
            errors["email"] = f"This email is already registered ({reg})."
        if mobile and m == mobile:
            errors["mobile"] = f"This mobile number is already registered ({reg})."
    return errors


def _load(db: Session, student_id: str, actor: AppUser) -> Student:
    s = db.execute(
        select(Student)
        .options(joinedload(Student.year), joinedload(Student.counsellor))
        .where(Student.id == student_id)
    ).scalar_one_or_none()
    if not s or not can_see_student(actor, s):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such student, or not assigned to you.")
    return s


def _require(db: Session, d: StudentIn) -> None:
    """422 for every registration field the Super Admin has made mandatory and the form left blank."""
    if missing := missing_fields(db, d.model_dump()):
        raise HTTPException(422, missing)


def _fields(d: StudentIn) -> dict:
    """Registration form -> Student columns (the SSC-marksheet name is stored as `name`)."""
    return dict(
        name=d.student_name_ssc, father_name=d.father_name, dob=d.dob, ssc_board=d.ssc_board, hsc_board=d.hsc_board, caste_category=d.category,
        defence_quota=d.defence_quota, pwd_quota=d.pwd_quota, email=d.email, mobile=d.mobile,
        ssc_score_mode=d.ssc_score_mode, hsc_score_mode=d.hsc_score_mode,
        ssc_total_marks=d.ssc_total_marks, hsc_total_marks=d.hsc_total_marks, cet_marks=d.cet_marks, jee_marks=d.jee_marks,
    )


def _create(db: Session, data: StudentIn, year: AdmissionYear, counsellor: AppUser, actor: AppUser) -> Student:
    s = Student(
        registration_id=next_registration_id(db, year.start_year),
        **_fields(data),
        year_id=year.id,
        counsellor_id=counsellor.id,
        created_by_id=actor.id,
        status=StudentStatus.invited,
    )
    db.add(s)
    db.flush()
    s.year, s.counsellor = year, counsellor
    return s


# ───────────────────────── list (FR-6.1) ─────────────────────────

@router.get("", response_model=StudentPage)
def list_students(
    status_: StudentStatus | None = Query(None, alias="status"),
    category: str | None = None,
    year_id: int | None = None,
    counsellor_id: str | None = None,
    q: str | None = Query(None, max_length=100),
    created_from: date | None = None,
    created_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    actor: AppUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    scope = []
    if actor.role != Role.super_admin:
        scope.append(Student.counsellor_id == actor.id)
    elif counsellor_id:
        scope.append(Student.counsellor_id == counsellor_id)
    if category:
        scope.append(Student.caste_category == category)
    if year_id:
        scope.append(Student.year_id == year_id)
    if q:
        term = q.strip()
        digits = re.sub(r"\D", "", term)
        like = f"%{term.lower()}%"
        conds = [func.lower(Student.name).like(like), func.lower(Student.registration_id).like(like), func.lower(Student.email).like(like)]
        if len(digits) >= 4:
            conds.append(Student.mobile.like(f"%{digits[-10:]}%"))
        scope.append(or_(*conds))
    if created_from:
        scope.append(Student.created_at >= datetime.combine(created_from, time.min, tzinfo=timezone.utc))
    if created_to:
        scope.append(Student.created_at < datetime.combine(created_to + timedelta(days=1), time.min, tzinfo=timezone.utc))

    counts = status_counts(db, scope)  # pipeline counts ignore the status filter itself
    filters = scope + ([Student.status == status_] if status_ else [])

    total = db.execute(select(func.count()).select_from(Student).where(*filters)).scalar_one()
    rows = db.execute(
        select(Student)
        .options(joinedload(Student.year), joinedload(Student.counsellor))
        .where(*filters)
        .order_by(Student.status_changed_at.desc(), Student.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).scalars().all()

    # Latest invite per listed student, in one query.
    invites: dict[str, InviteToken] = {}
    if rows:
        for inv in db.execute(
            select(InviteToken).where(InviteToken.student_id.in_([r.id for r in rows])).order_by(InviteToken.created_at)
        ).scalars():
            invites[inv.student_id] = inv

    return StudentPage(
        items=[student_out(r, invites.get(r.id)) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        counts=counts,
        server_time=now(),
    )


# ───────────────────────── register (FR-1.1, FR-1.3, FR-1.5) ─────────────────────────

@router.post("", response_model=StudentOut, status_code=201)
def register_student(
    body: StudentIn,
    request: Request,
    background: BackgroundTasks,
    actor: AppUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    year = _resolve_year(db, body.year_id)
    _require(db, body)
    if dup := _duplicates(db, body.email, body.mobile):
        raise HTTPException(status.HTTP_409_CONFLICT, dup)
    s = _create(db, body, year, actor, actor)  # always assigned to the person who registers the student
    audit(db, request, action="student.registered", actor_type="user", actor_id=actor.id, entity="student",
          entity_id=s.id, detail={"registration_id": s.registration_id})
    inv = issue_invite(db, request, background, s, actor)
    db.commit()
    out = student_out(s, inv)
    out.upload_url = portal_link(invite_token_for(inv.id)[0])  # still shown if the email cannot be sent
    return out


# ───────────────────────── bulk CSV (FR-1.2) ─────────────────────────

CSV_COLUMNS = [
    "student_name_ssc", "father_name", "dob", "ssc_board", "hsc_board", "category", "defence_quota", "pwd_quota", "email", "mobile",
    "ssc_total_marks", "hsc_total_marks", "cet_marks", "jee_marks", "counsellor_email", "admission_year", "ssc_score_mode", "hsc_score_mode",
]
REQUIRED_COLUMNS = {"student_name_ssc", "father_name", "dob", "ssc_board", "hsc_board", "category", "email"}  # marks are optional unless the Super Admin requires them
HEADER_ALIASES = {
    "name": "student_name_ssc", "full_name": "student_name_ssc", "student_name": "student_name_ssc",
    "date_of_birth": "dob", "email_id": "email", "e-mail": "email", "mobile_number": "mobile", "phone": "mobile",
    "counsellor": "counsellor_email", "year": "admission_year",
    **{c: c for c in CSV_COLUMNS},
}
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y")
YES = {"yes", "y", "true", "1"}


def _parse_date(value: str) -> date:
    v = (value or "").strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError("Use DD-MM-YYYY or YYYY-MM-DD.")


@router.get("/bulk/template", response_class=PlainTextResponse)
def bulk_template(_: AppUser = Depends(current_user)):
    sample = (",".join(CSV_COLUMNS) + "\n"
              "Rahul Suresh Patil,Suresh Patil,14-03-2008,Maharashtra State Board,Maharashtra State Board,General,no,no,rahul.patil@gmail.com,9876543210,88.4,82.5,,,,2026-27,percentage,percentage\n")
    return PlainTextResponse(sample, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="students-template.csv"'})


@router.post("/bulk", response_model=BulkResult)
async def bulk_register(
    request: Request,
    background: BackgroundTasks,
    file: UploadFile = File(...),
    dry_run: bool = Query(True, description="Validate only. Send false to create the valid rows and email invites."),
    actor: AppUser = Depends(current_user),
    db: Session = Depends(get_db),
):
    raw = await file.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "The file is over 1 MB. Split it into smaller files.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(422, "Save the file as CSV UTF-8 and upload it again.")

    try:  # Excel in some locales saves with ";" or tabs
        dialect = csv.Sniffer().sniff(text.splitlines()[0] if text.strip() else "", delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise HTTPException(422, "The file is empty.")
    mapping = {h: HEADER_ALIASES.get(re.sub(r"[\s-]+", "_", (h or "").strip().lower())) for h in reader.fieldnames}
    missing = REQUIRED_COLUMNS - set(mapping.values())
    if missing:
        raise HTTPException(
            422,
            f"Missing column(s): {', '.join(sorted(missing))}. Download the template to see the expected columns.",
        )

    years = {y.label: y for y in db.execute(select(AdmissionYear)).scalars()}
    default_year = active_year(db)
    users = {u.email: u for u in db.execute(select(AppUser).where(AppUser.is_active.is_(True))).scalars()}

    results: list[BulkRowResult] = []
    to_create: list[tuple[BulkRowResult, StudentIn, AdmissionYear, AppUser]] = []
    seen_email: dict[str, int] = {}
    seen_mobile: dict[str, int] = {}

    for idx, row in enumerate(reader, start=2):  # row 1 is the header
        if idx - 1 > MAX_CSV_ROWS:
            raise HTTPException(422, f"Up to {MAX_CSV_ROWS} students per file.")
        rec = {mapping[k]: (v or "").strip() for k, v in row.items() if k in mapping and mapping[k]}
        if not any(rec.values()):
            continue  # blank line
        res = BulkRowResult(row=idx, ok=False, name=rec.get("student_name_ssc") or None, email=(rec.get("email") or "").lower() or None)
        errors: dict[str, str] = {}

        try:
            dob = _parse_date(rec.get("dob", ""))
        except ValueError as e:
            errors["dob"] = str(e)
            dob = date(2008, 1, 1)  # placeholder so the other fields are still checked

        kw = {k: rec.get(k) or None for k in CSV_COLUMNS if k not in ("counsellor_email", "admission_year")}
        kw.update(dob=dob, defence_quota=(rec.get("defence_quota") or "").lower() in YES, pwd_quota=(rec.get("pwd_quota") or "").lower() in YES)
        data = None
        try:
            data = StudentIn(**kw)
        except ValidationError as e:
            for err in e.errors():
                errors.setdefault(str(err["loc"][0]), err["msg"].removeprefix("Value error, "))
        if data is not None:
            errors.update(missing_fields(db, data.model_dump()))
        if errors:
            data = None

        year = default_year
        if rec.get("admission_year"):
            year = years.get(rec["admission_year"])
            if not year:
                errors["admission_year"] = f"Unknown admission year “{rec['admission_year']}”. Use one like {default_year.label if default_year else '2026-27'}."
        if not year and "admission_year" not in errors:
            errors["admission_year"] = "No admission year is set up."

        counsellor = actor
        if rec.get("counsellor_email"):
            c = users.get(rec["counsellor_email"].lower())
            if not c:
                errors["counsellor_email"] = "No active counsellor with this email."
            elif actor.role != Role.super_admin and c.id != actor.id:
                errors["counsellor_email"] = "Counsellors can only register students for themselves."
            else:
                counsellor = c

        if data:
            if data.email in seen_email:
                errors["email"] = f"Same email as row {seen_email[data.email]}."
            if data.mobile and data.mobile in seen_mobile:
                errors["mobile"] = f"Same mobile as row {seen_mobile[data.mobile]}."
            seen_email.setdefault(data.email, idx)
            if data.mobile:
                seen_mobile.setdefault(data.mobile, idx)
            for k, v in _duplicates(db, data.email, data.mobile).items():
                errors.setdefault(k, v)

        res.errors = errors
        res.ok = not errors
        results.append(res)
        if res.ok:
            to_create.append((res, data, year, counsellor))

    created = 0
    if not dry_run and to_create:
        for res, data, year, counsellor in to_create:
            s = _create(db, data, year, counsellor, actor)
            res.registration_id = s.registration_id
            issue_invite(db, request, background, s, actor)
            created += 1
        audit(db, request, action="student.bulk_registered", actor_type="user", actor_id=actor.id,
              detail={"file": file.filename, "rows": len(results), "created": created})
        db.commit()

    return BulkResult(dry_run=dry_run, total_rows=len(results), valid_rows=len(to_create), created=created, rows=results)


# ───────────────────────── detail / edit ─────────────────────────

@router.get("/{student_id}", response_model=StudentDetail)
def student_detail(student_id: str, request: Request, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    invites = db.execute(
        select(InviteToken).where(InviteToken.student_id == s.id).order_by(InviteToken.created_at.desc())
    ).scalars().all()
    emails = db.execute(
        select(EmailMessage).where(EmailMessage.student_id == s.id).order_by(EmailMessage.created_at.desc()).limit(50)
    ).scalars().all()
    activity_rows = db.execute(
        select(AuditLog, AppUser.name)
        .outerjoin(AppUser, AppUser.id == AuditLog.actor_id)
        .where(or_((AuditLog.entity == "student") & (AuditLog.entity_id == s.id), (AuditLog.actor_type == "student") & (AuditLog.actor_id == s.id)))
        .where(AuditLog.action != "student.viewed")
        .order_by(AuditLog.at.desc())
        .limit(100)
    ).all()
    activity = []
    for row, actor_name in activity_rows:
        item = AuditOut.model_validate(row)
        item.actor_name = actor_name or (s.name if row.actor_type == "student" else None)
        activity.append(item)

    audit(db, request, action="student.viewed", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id)
    db.commit()
    return StudentDetail(
        student=student_out(s, invites[0] if invites else None),
        invites=[invite_out(i) for i in invites],
        emails=[EmailOut.model_validate(e) for e in emails],
        activity=activity,
    )


@router.patch("/{student_id}", response_model=StudentOut)
def update_student(student_id: str, body: StudentIn, request: Request, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """Correct registration details. Allowed until the documents have been reviewed."""
    s = _load(db, student_id, actor)
    if s.status in (StudentStatus.reviewed, StudentStatus.report_ready):  # open until the review is finished, so a rejected student can be corrected
        raise HTTPException(status.HTTP_409_CONFLICT, "Details are locked once the documents have been reviewed.")
    _require(db, body)
    if dup := _duplicates(db, body.email, body.mobile, exclude_id=s.id):
        raise HTTPException(status.HTTP_409_CONFLICT, dup)
    changed = {}
    for field, new in _fields(body).items():
        if getattr(s, field) != new:
            changed[field] = f"…{new[-4:]}" if field == "mobile" and new else str(new)
            setattr(s, field, new)
    if changed:
        audit(db, request, action="student.updated", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id, detail=changed)
    db.commit()
    return student_out(s, latest_invite(db, s.id))


# ───────────────────────── invite links (FR-1.4) ─────────────────────────

@router.post("/{student_id}/invite", response_model=StudentOut)
def resend_invite(student_id: str, request: Request, background: BackgroundTasks, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    inv = issue_invite(db, request, background, s, actor, action="invite.resent")
    db.commit()
    out = student_out(s, inv)
    out.upload_url = portal_link(invite_token_for(inv.id)[0])
    return out


@router.post("/{student_id}/invite/revoke", response_model=StudentOut)
def revoke_invite(student_id: str, request: Request, actor: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    s = _load(db, student_id, actor)
    t = now()
    revoked = 0
    for inv in db.execute(select(InviteToken).where(InviteToken.student_id == s.id, InviteToken.revoked_at.is_(None))).scalars():
        inv.revoked_at = t
        revoked += 1
    if not revoked:
        raise HTTPException(status.HTTP_409_CONFLICT, "There is no live link to revoke.")
    audit(db, request, action="invite.revoked", actor_type="user", actor_id=actor.id, entity="student", entity_id=s.id)
    db.commit()
    return student_out(s, latest_invite(db, s.id))
