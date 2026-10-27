"""Admin / counsellor sign-in with mandatory TOTP 2FA (section 13.2).

Step 1  POST /auth/admin/login  email + password → short-lived challenge
        (first sign-in also returns a TOTP secret to enrol in an authenticator app)
Step 2  POST /auth/admin/2fa    challenge + 6-digit code → session cookie (30-min sliding)
"""

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..config import get_settings
from ..db import get_db
from ..deps import current_user, issue_admin_session
from ..models import AppUser
from ..ratelimit import client_ip, limiter
from ..schemas import LoginIn, LoginOut, TwoFactorIn, UserOut
from ..security import (
    ADMIN_COOKIE,
    burn_password_check,
    hash_password,
    password_problem,
    new_totp_secret,
    sign,
    totp_uri,
    unsign,
    verify_password,
    verify_totp,
)
from ..services import now

router = APIRouter(prefix="/auth/admin", tags=["auth"])

BAD_LOGIN = "Email or password is incorrect."


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    email = body.email.lower()
    limiter.hit(f"login:ip:{client_ip(request)}", limit=20, window_s=900)
    limiter.hit(f"login:email:{email}:{client_ip(request)}", limit=5, window_s=900)  # per email and address, so a stranger cannot lock the admin out

    user = db.execute(select(AppUser).where(AppUser.email == email)).scalar_one_or_none()
    if user is None:
        burn_password_check(body.password)
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        audit(db, request, action="auth.login_failed", actor_type="anonymous", detail={"email": email})
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, BAD_LOGIN)

    ttl = timedelta(minutes=get_settings().challenge_minutes)
    if user.totp_confirmed and user.totp_secret:
        challenge = sign({"typ": "2fa", "sub": user.id, "ep": user.session_epoch}, ttl)
        return LoginOut(stage="2fa", challenge=challenge)

    # First sign-in (or after a 2FA reset): enrol an authenticator app.
    if not user.totp_secret:
        user.totp_secret = new_totp_secret()
        db.commit()
    challenge = sign({"typ": "2fa", "sub": user.id, "ep": user.session_epoch, "setup": True}, ttl)
    return LoginOut(
        stage="2fa_setup", challenge=challenge, otpauth_uri=totp_uri(user.totp_secret, user.email), secret=user.totp_secret
    )


@router.post("/2fa", response_model=UserOut)
def second_factor(body: TwoFactorIn, request: Request, response: Response, db: Session = Depends(get_db)):
    data = unsign(body.challenge, "2fa")
    if not data:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in step expired. Enter your password again.")
    limiter.hit(f"2fa:{data['sub']}", limit=5, window_s=300)
    user = db.get(AppUser, data["sub"])
    if not user or not user.is_active or user.session_epoch != data.get("ep") or not user.totp_secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in step expired. Enter your password again.")
    if not verify_totp(user.totp_secret, body.code):
        audit(db, request, action="auth.2fa_failed", actor_type="user", actor_id=user.id)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code is not right. Check the time on your phone and try the newest code.")

    if data.get("setup"):
        user.totp_confirmed = True
        audit(db, request, action="auth.2fa_enrolled", actor_type="user", actor_id=user.id)
    user.last_login_at = now()
    audit(db, request, action="auth.login", actor_type="user", actor_id=user.id)
    db.commit()
    issue_admin_session(response, user)
    return user


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(ADMIN_COOKIE)
    data = unsign(raw, "admin") if raw else None
    if data:
        audit(db, request, action="auth.logout", actor_type="user", actor_id=data["sub"])
        db.commit()
    response.delete_cookie(ADMIN_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
def me(user: AppUser = Depends(current_user)):
    return user


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/password", status_code=204)
def change_password(body: PasswordChangeIn, request: Request, response: Response, user: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    limiter.hit(f"pw:{user.id}", limit=5, window_s=900)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, {"current_password": "Current password is incorrect."})
    if problem := password_problem(body.new_password):
        raise HTTPException(422, {"new_password": problem})
    user.password_hash = hash_password(body.new_password)
    user.session_epoch += 1  # sign out other devices
    audit(db, request, action="auth.password_changed", actor_type="user", actor_id=user.id)
    db.commit()
    issue_admin_session(response, user)  # keep this device signed in
