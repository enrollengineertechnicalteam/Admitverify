"""Request dependencies: sessions, role checks, CSRF guard."""

from __future__ import annotations

from datetime import timedelta

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AppUser, InviteToken, Role, Student
from .security import ADMIN_COOKIE, STUDENT_COOKIE, sign, unsign

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "x-av-csrf"
POLL_HEADER = "x-av-background-poll"


def csrf_guard(request: Request) -> None:
    """Cookies are SameSite=Lax; additionally every state-changing call must carry a custom
    header, which a cross-site form or image tag cannot set."""
    if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing CSRF header.")


def set_cookie(response: Response, name: str, value: str, max_age: int) -> None:
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="lax",
        path="/",
    )


def issue_admin_session(response: Response, user: AppUser) -> None:
    minutes = get_settings().admin_session_minutes
    token = sign({"typ": "admin", "sub": user.id, "ep": user.session_epoch}, timedelta(minutes=minutes))
    set_cookie(response, ADMIN_COOKIE, token, minutes * 60)


def current_user(request: Request, response: Response, db: Session = Depends(get_db)) -> AppUser:
    raw = request.cookies.get(ADMIN_COOKIE)
    data = unsign(raw, "admin") if raw else None
    if not data:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
    user = db.get(AppUser, data["sub"])
    if not user or not user.is_active or user.session_epoch != data.get("ep"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Your session has ended. Sign in again.")
    # Sliding 30-minute idle timeout: every authenticated call extends the session, except the page's own background polling,
    # which would otherwise keep an unattended tab signed in for ever.
    if request.headers.get(POLL_HEADER) != "1":
        issue_admin_session(response, user)
    return user


def require_super_admin(user: AppUser = Depends(current_user)) -> AppUser:
    if user.role != Role.super_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a super admin can do this.")
    return user


def current_student(request: Request, db: Session = Depends(get_db)) -> Student:
    raw = request.cookies.get(STUDENT_COOKIE)
    data = unsign(raw, "student") if raw else None
    if not data:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Open the link from your email to continue.")
    student = db.get(Student, data["sub"])
    invite = db.get(InviteToken, data.get("inv", ""))
    # Revoking the link (or sending a new one) also ends any session opened with it.
    if not student or not invite or invite.revoked_at is not None or invite.student_id != student.id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This session has ended. Ask your counsellor for a new link.")
    return student


def can_see_student(user: AppUser, student: Student) -> bool:
    return user.role == Role.super_admin or student.counsellor_id == user.id
