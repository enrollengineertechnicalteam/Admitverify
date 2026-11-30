"""Business logic shared by the routers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import BackgroundTasks, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .audit import audit
from .config import get_settings
from .emailer import invite_email, send_logged
from .models import (
    AdmissionYear,
    AppUser,
    EmailKind,
    EmailMessage,
    InviteToken,
    RegistrationCounter,
    Student,
    StudentStatus,
)
from .schemas import CounsellorRef, InviteOut, StudentOut
from .models import uuid_str
from .security import invite_token_for


def now() -> datetime:
    return datetime.now(timezone.utc)


# ── registration IDs: AV-2026-000123 ──
def next_registration_id(db: Session, start_year: int) -> str:
    counter = db.execute(
        select(RegistrationCounter).where(RegistrationCounter.start_year == start_year).with_for_update()
    ).scalar_one_or_none()
    if counter is None:
        counter = RegistrationCounter(start_year=start_year, last_seq=0)
        db.add(counter)
        db.flush()
    counter.last_seq += 1
    return f"AV-{start_year}-{counter.last_seq:06d}"


def active_year(db: Session) -> AdmissionYear | None:
    return db.execute(select(AdmissionYear).where(AdmissionYear.is_active.is_(True))).scalars().first()


# ── invite state ──
def invite_state(inv: InviteToken | None) -> str:
    if inv is None:
        return "none"
    if inv.revoked_at:
        return "revoked"
    if inv.used_at:
        return "used"
    if inv.expires_at <= now():
        return "expired"
    if inv.opened_at:
        return "opened"
    return "active"


def latest_invite(db: Session, student_id: str) -> InviteToken | None:
    return db.execute(
        select(InviteToken).where(InviteToken.student_id == student_id).order_by(InviteToken.created_at.desc())
    ).scalars().first()


def invite_out(inv: InviteToken) -> InviteOut:
    return InviteOut.model_validate({**{c: getattr(inv, c) for c in InviteOut.model_fields if c != "state"}, "state": invite_state(inv)})


def portal_link(raw_token: str) -> str:
    return f"{get_settings().public_app_url.rstrip('/')}/portal/{raw_token}"


def student_out(s: Student, inv: InviteToken | None = None, *, with_invite: bool = True) -> StudentOut:
    return StudentOut(
        id=s.id,
        registration_id=s.registration_id,
        name=s.name,
        email=s.email,
        mobile=s.mobile,
        dob=s.dob,
        year_label=s.year.label,
        category=s.caste_category,
        father_name=s.father_name,
        ssc_board=s.ssc_board,
        hsc_board=s.hsc_board,
        defence_quota=s.defence_quota,
        pwd_quota=s.pwd_quota,
        ssc_score_mode=s.ssc_score_mode,
        hsc_score_mode=s.hsc_score_mode,
        ssc_total_marks=s.ssc_total_marks,
        hsc_total_marks=s.hsc_total_marks,
        cet_marks=s.cet_marks,
        jee_marks=s.jee_marks,
        counsellor=CounsellorRef.model_validate(s.counsellor),
        status=s.status,
        status_changed_at=s.status_changed_at,
        created_at=s.created_at,
        invite_expires_at=inv.expires_at if inv else None,
        invite_state=invite_state(inv) if with_invite else None,
    )


def set_status(s: Student, status: StudentStatus) -> None:
    if s.status != status:
        s.status = status
        s.status_changed_at = now()


# ── invites (FR-1.3, FR-1.4) ──
def _new_invite(db: Session, student: Student, actor: AppUser) -> InviteToken:
    """Revoke any live link and create a new one (flushed, not committed)."""
    t = now()
    for old in db.execute(
        select(InviteToken).where(InviteToken.student_id == student.id, InviteToken.revoked_at.is_(None))
    ).scalars():
        old.revoked_at = t  # any earlier link, used or not, stops working (and ends its session)
    inv_id = uuid_str()
    inv = InviteToken(
        id=inv_id, student_id=student.id, token_hash=invite_token_for(inv_id)[1], created_by_id=actor.id,
        expires_at=t + timedelta(days=get_settings().invite_valid_days),
    )
    db.add(inv)
    db.flush()
    return inv


def _invite_mail(db: Session, student: Student, inv: InviteToken) -> tuple[EmailMessage, str, str]:
    """The delivery-log row for emailing this invite's /portal link, plus the message bodies."""
    subject, text, html = invite_email(portal_link(invite_token_for(inv.id)[0]), student_name=student.name)
    msg = EmailMessage(student_id=student.id, invite_id=inv.id, kind=EmailKind.invite, to_address=student.email, subject=subject)
    db.add(msg)
    db.flush()
    return msg, text, html


def issue_invite(
    db: Session,
    request: Request | None,
    background: BackgroundTasks,
    student: Student,
    actor: AppUser,
    *,
    action: str = "invite.sent",
) -> InviteToken:
    """Revoke any live link, create a new single-use link and queue the email.

    Caller commits; the email goes out after the response via BackgroundTasks, so the transaction is
    committed before the background task reads the email row. A failed send is recorded on that row
    (and in the audit log) and never affects the registration.
    """
    inv = _new_invite(db, student, actor)
    msg, text, html = _invite_mail(db, student, inv)
    audit(
        db, request, action=action, actor_type="user", actor_id=actor.id,
        entity="student", entity_id=student.id, detail={"invite_id": inv.id, "expires_at": inv.expires_at.isoformat()},
    )
    background.add_task(send_logged, msg.id, text, html)
    return inv


def send_invite_now(db: Session, request: Request | None, student: Student, actor: AppUser) -> tuple[str, EmailMessage]:
    """Email the student's upload link and wait for the outcome. The live link is re-sent as it is, so links
    already copied or emailed keep working; a new link is made only when none is live."""
    inv = latest_invite(db, student.id)
    fresh = inv is None or invite_state(inv) in ("revoked", "expired")
    if fresh:
        inv = _new_invite(db, student, actor)
    msg, text, html = _invite_mail(db, student, inv)
    audit(db, request, action="invite.sent" if fresh else "invite.emailed", actor_type="user", actor_id=actor.id,
          entity="student", entity_id=student.id, detail={"invite_id": inv.id})
    db.commit()
    send_logged(msg.id, text, html)  # records sent / failed on the row
    db.refresh(msg)
    return portal_link(invite_token_for(inv.id)[0]), msg


def status_counts(db: Session, base_filter) -> dict[str, int]:
    rows = db.execute(select(Student.status, func.count()).where(*base_filter).group_by(Student.status)).all()
    counts = {st.value: 0 for st in StudentStatus}
    for status, n in rows:
        counts[status.value if hasattr(status, "value") else status] = n
    return counts
