"""Student sign-in: emailed link + 6-digit email OTP (FR-3.1, section 4).

GET  /auth/invite/{token}        check the link; returns masked hints only (no side effects, so
                                 mail-scanner prefetches cannot burn an OTP or fake "opened")
POST /auth/invite/{token}/start  student presses "Email me a code" → OTP sent, link marked opened
POST /auth/otp/verify            code → student session; link consumed (single use); status Link opened
POST /auth/otp/resend            new code, limited to 3 per 15 minutes
GET  /me                         welcome page data
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..db import get_db
from ..deps import current_student, set_cookie
from ..emailer import otp_email, send_logged
from ..models import EmailKind, EmailMessage, EmailStatus, InviteToken, OtpCode, Student, StudentStatus
from ..ratelimit import client_ip, limiter
from ..schemas import InviteOpenOut, MeOut, OtpResendIn, OtpVerifyIn
from ..security import STUDENT_COOKIE, constant_eq, new_otp, otp_hash, sha256, sign, unsign
from ..services import invite_state, now, set_status

router = APIRouter(tags=["student portal"])

LINK_MESSAGES = {
    "revoked": "This link has been replaced or cancelled. Use the newest email from your counsellor, or ask them to send a new link.",
    "used": "This link has already been used. Ask your counsellor to send a new link.",
    "expired": "This link has expired. Ask your counsellor to send a new link.",
}


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    shown = local[:2] if len(local) > 3 else local[:1]
    return f"{shown}{'•' * max(3, len(local) - len(shown))}@{domain}"


def _invite_for_token(db: Session, token: str) -> InviteToken:
    inv = db.execute(select(InviteToken).where(InviteToken.token_hash == sha256(token))).scalar_one_or_none()
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This link is not valid. Check that you opened the full link from the email.")
    state = invite_state(inv)
    if state in LINK_MESSAGES:
        raise HTTPException(status.HTTP_410_GONE, {"state": state, "message": LINK_MESSAGES[state]})
    return inv


def _invite_for_challenge(db: Session, challenge: str) -> InviteToken:
    data = unsign(challenge, "otp")
    inv = db.get(InviteToken, data["inv"]) if data else None
    if inv is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This step has expired. Open the link from your email again.")
    state = invite_state(inv)
    if state in LINK_MESSAGES:
        raise HTTPException(status.HTTP_410_GONE, {"state": state, "message": LINK_MESSAGES[state]})
    return inv


def _challenge(inv: InviteToken) -> str:
    return sign({"typ": "otp", "inv": inv.id}, timedelta(minutes=30))


def _send_otp(db: Session, request: Request, background: BackgroundTasks, inv: InviteToken, student: Student) -> None:
    s = get_settings()
    window_start = now() - timedelta(minutes=s.otp_send_window_minutes)
    recent = db.execute(
        select(func.count()).select_from(OtpCode).where(OtpCode.invite_id == inv.id, OtpCode.created_at >= window_start)
    ).scalar_one()
    if recent >= s.otp_max_sends_per_window:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"We have sent {recent} codes in the last {s.otp_send_window_minutes} minutes. Wait a few minutes, then ask for a new code.",
        )
    # Only the newest code works.
    for old in db.execute(select(OtpCode).where(OtpCode.invite_id == inv.id, OtpCode.consumed_at.is_(None))).scalars():
        old.consumed_at = now()
    code, code_hash = new_otp()
    db.add(OtpCode(invite_id=inv.id, code_hash=code_hash, expires_at=now() + timedelta(minutes=s.otp_valid_minutes)))
    _subject, text, html = otp_email(student.name.split(" ")[0], code, s.otp_valid_minutes)
    msg = EmailMessage(student_id=student.id, invite_id=inv.id, kind=EmailKind.otp, to_address=student.email, subject="Sign-in code")
    db.add(msg)
    db.flush()
    audit(db, request, action="otp.sent", actor_type="student", actor_id=student.id, entity="student", entity_id=student.id)
    background.add_task(send_logged, msg.id, text, html)


@router.get("/auth/invite/{token}", response_model=InviteOpenOut)
def check_invite(token: str, request: Request, db: Session = Depends(get_db)):
    limiter.hit(f"invite:ip:{client_ip(request)}", limit=30, window_s=300)
    inv = _invite_for_token(db, token)
    student = db.get(Student, inv.student_id)
    return InviteOpenOut(challenge="", email_hint=_mask_email(student.email), name_hint=student.name.split(" ")[0])


@router.post("/auth/invite/{token}/start", response_model=InviteOpenOut)
def start_invite(token: str, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    limiter.hit(f"invite:ip:{client_ip(request)}", limit=30, window_s=300)
    inv = _invite_for_token(db, token)
    student = db.get(Student, inv.student_id)
    if inv.opened_at is None:
        inv.opened_at = now()
        invite_mail = db.execute(
            select(EmailMessage).where(EmailMessage.invite_id == inv.id, EmailMessage.kind == EmailKind.invite)
        ).scalar_one_or_none()
        if invite_mail and invite_mail.status in (EmailStatus.sent, EmailStatus.queued):
            invite_mail.status = EmailStatus.opened
            invite_mail.opened_at = inv.opened_at
        audit(db, request, action="invite.opened", actor_type="student", actor_id=student.id, entity="student", entity_id=student.id)
    _send_otp(db, request, background, inv, student)
    db.commit()
    return InviteOpenOut(challenge=_challenge(inv), email_hint=_mask_email(student.email), name_hint=student.name.split(" ")[0])


@router.post("/auth/otp/resend", status_code=204)
def resend_otp(body: OtpResendIn, request: Request, background: BackgroundTasks, db: Session = Depends(get_db)):
    inv = _invite_for_challenge(db, body.challenge)
    _send_otp(db, request, background, inv, db.get(Student, inv.student_id))
    db.commit()


@router.post("/auth/otp/verify", response_model=MeOut)
def verify_otp(body: OtpVerifyIn, request: Request, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    inv = _invite_for_challenge(db, body.challenge)
    limiter.hit(f"otp:{inv.id}", limit=10, window_s=900)
    student = db.get(Student, inv.student_id)
    otp = db.execute(
        select(OtpCode).where(OtpCode.invite_id == inv.id, OtpCode.consumed_at.is_(None)).order_by(OtpCode.created_at.desc())
    ).scalars().first()
    if otp is None or otp.expires_at <= now():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"code": "expired", "message": "This code has expired. Ask for a new code."})
    if otp.attempts >= s.otp_max_attempts:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"code": "locked", "message": "Too many wrong codes. Ask for a new code."})

    otp.attempts += 1
    if not constant_eq(otp.code_hash, otp_hash(body.code.strip())):
        left = s.otp_max_attempts - otp.attempts
        audit(db, request, action="otp.failed", actor_type="student", actor_id=student.id, entity="student", entity_id=student.id,
              detail={"attempts_left": left})
        db.commit()
        msg = f"That code is not right. {left} {'try' if left == 1 else 'tries'} left." if left else "Too many wrong codes. Ask for a new code."
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"code": "wrong" if left else "locked", "message": msg, "attempts_left": left})

    t = now()
    otp.consumed_at = t
    inv.used_at = t  # single use: the link cannot be opened again
    if student.status == StudentStatus.invited:
        set_status(student, StudentStatus.link_opened)
    audit(db, request, action="otp.verified", actor_type="student", actor_id=student.id, entity="student", entity_id=student.id)
    db.commit()

    # Session lasts until the link's own expiry; a new link is needed after that.
    ttl = max(inv.expires_at - t, timedelta(hours=1))
    token = sign({"typ": "student", "sub": student.id, "inv": inv.id}, ttl)
    set_cookie(response, STUDENT_COOKIE, token, int(ttl.total_seconds()))
    return _me(student)


def _me(student: Student) -> MeOut:
    return MeOut(
        registration_id=student.registration_id,
        name=student.name,
        email=student.email,
        mobile_hint=f"••••••{student.mobile[-4:]}" if student.mobile else "",
        dob=student.dob,
        year_label=student.year.label,
        status=student.status,
        counsellor_name=student.counsellor.name,
    )


@router.get("/me", response_model=MeOut)
def me(student: Student = Depends(current_student)):
    return _me(student)


@router.post("/me/logout", status_code=204)
def student_logout(response: Response):
    response.delete_cookie(STUDENT_COOKIE, path="/")
