"""Admin / counsellor accounts. Super admin manages; everyone can list counsellors for pickers."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import current_user, require_super_admin
from ..models import AppUser, Role
from ..schemas import CounsellorRef, UserCreateIn, UserOut, UserPatchIn
from ..security import hash_password, password_problem

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserOut])
def list_users(_: AppUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    return db.execute(select(AppUser).order_by(AppUser.role, AppUser.name)).scalars().all()


@router.get("/counsellors", response_model=list[CounsellorRef])
def list_counsellors(user: AppUser = Depends(current_user), db: Session = Depends(get_db)):
    """People a student can be assigned to. A counsellor only ever sees themself."""
    if user.role != Role.super_admin:
        return [user]
    return db.execute(select(AppUser).where(AppUser.is_active.is_(True)).order_by(AppUser.name)).scalars().all()


@router.post("", response_model=UserOut, status_code=201)
def create_user(body: UserCreateIn, request: Request, actor: AppUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.execute(select(AppUser).where(AppUser.email == email)).scalar_one_or_none():
        raise HTTPException(status.HTTP_409_CONFLICT, {"email": "An account with this email already exists."})
    if problem := password_problem(body.password):
        raise HTTPException(422, {"password": problem})
    user = AppUser(role=body.role, name=body.name.strip(), email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    audit(db, request, action="user.created", actor_type="user", actor_id=actor.id, entity="app_user", entity_id=user.id,
          detail={"role": body.role.value, "email": email})
    db.commit()
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(user_id: str, body: UserPatchIn, request: Request, actor: AppUser = Depends(require_super_admin), db: Session = Depends(get_db)):
    user = db.get(AppUser, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such user.")
    changes: dict = {}
    if body.name is not None:
        user.name = body.name.strip()
        changes["name"] = user.name
    if body.is_active is not None and body.is_active != user.is_active:
        if user.id == actor.id and not body.is_active:
            raise HTTPException(status.HTTP_409_CONFLICT, "You cannot deactivate your own account.")
        user.is_active = body.is_active
        user.session_epoch += 1
        changes["is_active"] = body.is_active
    if body.reset_2fa:
        user.totp_secret = None
        user.totp_confirmed = False
        user.session_epoch += 1
        changes["reset_2fa"] = True
    if body.password:
        if problem := password_problem(body.password):
            raise HTTPException(422, {"password": problem})
        user.password_hash = hash_password(body.password)
        user.session_epoch += 1
        changes["password"] = "changed"
    audit(db, request, action="user.updated", actor_type="user", actor_id=actor.id, entity="app_user", entity_id=user.id, detail=changes)
    db.commit()
    return user
