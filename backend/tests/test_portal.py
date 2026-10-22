from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import InviteToken

from .conftest import STUDENT, last_email, link_token, make_client, otp_code


def register(admin, **over):
    return admin.post("/api/v1/students", json={**STUDENT, **over}).json()


def open_link(token: str):
    c = make_client()
    check = c.get(f"/api/v1/auth/invite/{token}")
    assert check.status_code == 200, check.text
    assert check.json()["email_hint"].startswith("ra") and check.json()["name_hint"] == "Rahul"
    start = c.post(f"/api/v1/auth/invite/{token}/start")
    assert start.status_code == 200, start.text
    return c, start.json()["challenge"]


def test_full_link_and_otp_flow_sets_link_opened(admin):
    s = register(admin)
    token = link_token(last_email("rahul@example.com"))

    # Checking the link has no side effects (mail scanners prefetch links).
    make_client().get(f"/api/v1/auth/invite/{token}")
    assert admin.get(f"/api/v1/students/{s['id']}").json()["invites"][0]["opened_at"] is None

    c, challenge = open_link(token)
    detail = admin.get(f"/api/v1/students/{s['id']}").json()
    assert detail["invites"][0]["state"] == "opened"
    assert detail["student"]["status"] == "invited"  # becomes Link opened only after OTP

    code = otp_code(last_email("rahul@example.com"))
    r = c.post("/api/v1/auth/otp/verify", json={"challenge": challenge, "code": code})
    assert r.status_code == 200, r.text
    assert r.json()["registration_id"] == s["registration_id"]
    assert c.get("/api/v1/me").json()["status"] == "link_opened"

    page = admin.get("/api/v1/students").json()
    assert page["counts"]["link_opened"] == 1 and page["items"][0]["invite_state"] == "used"
    actions = [a["action"] for a in admin.get(f"/api/v1/students/{s['id']}").json()["activity"]]
    assert {"invite.opened", "otp.sent", "otp.verified"} <= set(actions)

    # Single use: the same link cannot be opened again.
    r = make_client().get(f"/api/v1/auth/invite/{token}")
    assert r.status_code == 410 and r.json()["detail"]["state"] == "used"


def test_forwarded_link_alone_is_not_enough(admin):
    register(admin)
    token = link_token(last_email())
    c, challenge = open_link(token)
    assert c.get("/api/v1/me").status_code == 401  # no session without the OTP


def test_wrong_codes_lock_after_five(admin):
    register(admin)
    c, challenge = open_link(link_token(last_email()))
    real = otp_code(last_email())
    wrong = "000000" if real != "000000" else "111111"
    for i in range(5):
        r = c.post("/api/v1/auth/otp/verify", json={"challenge": challenge, "code": wrong})
        assert r.status_code == 400
    assert r.json()["detail"]["code"] == "locked"
    r = c.post("/api/v1/auth/otp/verify", json={"challenge": challenge, "code": real})
    assert r.status_code == 400 and r.json()["detail"]["code"] == "locked"

    # A new code works.
    assert c.post("/api/v1/auth/otp/resend", json={"challenge": challenge}).status_code == 204
    r = c.post("/api/v1/auth/otp/verify", json={"challenge": challenge, "code": otp_code(last_email())})
    assert r.status_code == 200


def test_resend_code_limited(admin):
    register(admin)
    c, challenge = open_link(link_token(last_email()))  # 1st code
    assert c.post("/api/v1/auth/otp/resend", json={"challenge": challenge}).status_code == 204  # 2nd
    assert c.post("/api/v1/auth/otp/resend", json={"challenge": challenge}).status_code == 204  # 3rd
    assert c.post("/api/v1/auth/otp/resend", json={"challenge": challenge}).status_code == 429


def test_old_code_stops_working_after_resend(admin):
    register(admin)
    c, challenge = open_link(link_token(last_email()))
    first = otp_code(last_email())
    c.post("/api/v1/auth/otp/resend", json={"challenge": challenge})
    second = otp_code(last_email())
    if first != second:
        r = c.post("/api/v1/auth/otp/verify", json={"challenge": challenge, "code": first})
        assert r.status_code == 400


def test_resend_invite_revokes_old_link_and_session(admin):
    s = register(admin)
    old = link_token(last_email())
    c, challenge = open_link(old)
    c.post("/api/v1/auth/otp/verify", json={"challenge": challenge, "code": otp_code(last_email())})
    assert c.get("/api/v1/me").status_code == 200

    admin.post(f"/api/v1/students/{s['id']}/invite")
    new = link_token(last_email())
    assert new != old
    assert c.get("/api/v1/me").status_code == 401  # old session ended
    assert make_client().get(f"/api/v1/auth/invite/{old}").json()["detail"]["state"] == "revoked"
    assert make_client().get(f"/api/v1/auth/invite/{new}").status_code == 200


def test_revoke_and_expiry(admin):
    s = register(admin)
    token = link_token(last_email())
    assert admin.post(f"/api/v1/students/{s['id']}/invite/revoke").json()["invite_state"] == "revoked"
    assert admin.post(f"/api/v1/students/{s['id']}/invite/revoke").status_code == 409
    assert make_client().get(f"/api/v1/auth/invite/{token}").status_code == 410

    admin.post(f"/api/v1/students/{s['id']}/invite")
    token = link_token(last_email())
    db = SessionLocal()
    for inv in db.query(InviteToken).filter(InviteToken.revoked_at.is_(None)):
        inv.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    db.close()
    r = make_client().get(f"/api/v1/auth/invite/{token}")
    assert r.status_code == 410 and r.json()["detail"]["state"] == "expired"


def test_bogus_link(client):
    assert client.get("/api/v1/auth/invite/not-a-real-token").status_code == 404


def test_audit_scoping(admin):
    register(admin)
    rows = admin.get("/api/v1/audit").json()
    assert {"auth.login", "student.registered", "invite.sent"} <= {r["action"] for r in rows}
