"""Passwords, sessions, invite tokens, OTPs and TOTP (section 13.2)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

import jwt
import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from .config import get_settings

_ph = PasswordHasher()
ALGO = "HS256"

ADMIN_COOKIE = "av_admin"
STUDENT_COOKIE = "av_student"


# ── passwords ──
def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


# A real hash so login timing is the same whether or not the email exists.
_DUMMY_HASH = _ph.hash("timing-equaliser")


def burn_password_check(password: str) -> None:
    verify_password(password, _DUMMY_HASH)


def password_problem(password: str) -> str | None:
    if len(password) < 10:
        return "Use at least 10 characters."
    if password.lower() == password or password.upper() == password or not any(c.isdigit() for c in password):
        return "Mix upper- and lower-case letters and at least one number."
    return None


# ── signed tokens (sessions and short-lived challenges) ──
def _now() -> datetime:
    return datetime.now(timezone.utc)


def sign(payload: dict, ttl: timedelta) -> str:
    body = {**payload, "iat": int(_now().timestamp()), "exp": int((_now() + ttl).timestamp())}
    return jwt.encode(body, get_settings().secret_key, algorithm=ALGO)


def unsign(token: str, typ: str) -> dict | None:
    try:
        data = jwt.decode(token, get_settings().secret_key, algorithms=[ALGO])
    except jwt.PyJWTError:
        return None
    return data if data.get("typ") == typ else None


# ── random tokens stored as hashes ──
def invite_token_for(invite_id: str) -> tuple[str, str]:
    """Returns (raw link token, sha256 hex to store). The token is an HMAC of the invite id under the
    server secret: 256 bits, unguessable without the key, and re-derivable so an admin can copy the
    link again later without the raw token ever being stored."""
    mac = hmac.new(get_settings().secret_key.encode(), f"invite:{invite_id}".encode(), hashlib.sha256).digest()
    raw = base64.urlsafe_b64encode(mac).decode().rstrip("=")
    return raw, sha256(raw)


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def new_otp() -> tuple[str, str]:
    code = f"{secrets.randbelow(1_000_000):06d}"
    return code, otp_hash(code)


def otp_hash(code: str) -> str:
    # Keyed so a DB dump alone cannot brute-force the 10^6 space offline.
    return hmac.new(get_settings().secret_key.encode(), code.encode(), hashlib.sha256).hexdigest()


def constant_eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a, b)


# ── TOTP for admin 2FA ──
def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=get_settings().org_name)


def verify_totp(secret: str, code: str) -> bool:
    code = (code or "").strip().replace(" ", "")
    return code.isdigit() and len(code) == 6 and pyotp.TOTP(secret).verify(code, valid_window=1)
