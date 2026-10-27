"""Tests run against SQLite in memory by default, or against Postgres when
AV_TEST_DATABASE_URL is set (CI does this)."""

import os
import re
import tempfile

os.environ["AV_DATABASE_URL"] = os.environ.get("AV_TEST_DATABASE_URL") or "sqlite:///:memory:"
os.environ["AV_ENV"] = "test"
os.environ["AV_EMAIL_BACKEND"] = "console"
os.environ["AV_UPLOAD_DIR"] = tempfile.mkdtemp()
os.environ["GROQ_API_KEY"] = ""
os.environ["AV_SUPERADMIN_EMAIL"] = "boss@example.org"
os.environ["AV_SUPERADMIN_PASSWORD"] = "Sup3rSecret!pw"

import pyotp  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import models  # noqa: E402,F401
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.emailer import DEV_OUTBOX  # noqa: E402
from app.main import app  # noqa: E402
from app.ratelimit import limiter  # noqa: E402
from app.seed import seed  # noqa: E402

CSRF = {"X-AV-CSRF": "1"}


@pytest.fixture(autouse=True)
def no_vision_sleep(monkeypatch):
    from app import vision
    monkeypatch.setattr(vision, "_sleep", lambda s: None)  # retries and bulk spacing must not slow the tests


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    seed(db)
    db.close()
    DEV_OUTBOX.clear()
    limiter.reset()
    yield


def make_client() -> TestClient:
    c = TestClient(app, base_url="http://testserver")
    c.headers.update(CSRF)
    return c


@pytest.fixture
def client():
    return make_client()


def sign_in(c: TestClient, email: str, password: str) -> str:
    """Full password + TOTP sign-in; returns the TOTP secret."""
    r = c.post("/api/v1/auth/admin/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    body = r.json()
    secret = body["secret"]
    assert body["stage"] == "2fa_setup"
    r = c.post("/api/v1/auth/admin/2fa", json={"challenge": body["challenge"], "code": pyotp.TOTP(secret).now()})
    assert r.status_code == 200, r.text
    return secret


@pytest.fixture
def admin(client):
    sign_in(client, "boss@example.org", "Sup3rSecret!pw")
    return client


def last_email(to: str | None = None) -> dict:
    for m in DEV_OUTBOX:
        if to is None or m["to"] == to:
            return m
    raise AssertionError("no email captured")


def link_token(email: dict) -> str:
    return re.search(r"/(?:s|portal)/([A-Za-z0-9_\-]+)", email["text"]).group(1)


def otp_code(email: dict) -> str:
    return re.search(r"code is (\d{6})", email["text"]).group(1)


STUDENT = {
    "student_name_ssc": "Rahul Suresh Patil", "father_name": "Suresh Patil", "dob": "2008-03-14",
    "ssc_board": "Maharashtra State Board", "hsc_board": "Maharashtra State Board", "category": "OBC", "email": "rahul@gmail.com", "mobile": "9876543210",
    "ssc_total_marks": 88.4, "hsc_total_marks": 82.5,
}
