from .conftest import make_client, sign_in


def test_email_and_password_sign_in_immediately_without_2fa(client):
    r = client.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "Sup3rSecret!pw"})
    assert r.status_code == 200 and "set-cookie" in r.headers
    body = r.json()
    assert body["mfa_required"] is False and body["role"] == "super_admin" and body["email"] == "boss@example.org"
    assert not {"challenge", "secret", "otpauth_uri", "stage"} & set(body)  # no authenticator enrolment either
    assert client.get("/api/v1/auth/admin/me").status_code == 200  # the cookie from that one call is a full session
    assert client.post("/api/v1/auth/admin/2fa", json={"challenge": "x", "code": "123456"}).status_code in (404, 405)  # the step is gone


def test_wrong_password_and_unknown_email_look_the_same(client):
    a = client.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "nope"})
    b = client.post("/api/v1/auth/admin/login", json={"email": "ghost@example.org", "password": "nope"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_login_rate_limited(client):
    for _ in range(5):
        client.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "nope"})
    r = client.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "Sup3rSecret!pw"})
    assert r.status_code == 429


def test_csrf_header_required_for_writes():
    from fastapi.testclient import TestClient
    from app.main import app

    raw = TestClient(app)
    r = raw.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "Sup3rSecret!pw"})
    assert r.status_code == 403


def test_protected_routes_need_session(client):
    assert client.get("/api/v1/students").status_code == 401
    assert client.get("/api/v1/auth/admin/me").status_code == 401


def test_logout_and_deactivation_end_sessions(admin):
    r = admin.post("/api/v1/users", json={"name": "Asha Counsellor", "email": "asha@example.org", "password": "Counsel0rPass", "role": "counsellor"})
    assert r.status_code == 201
    c = make_client()
    sign_in(c, "asha@example.org", "Counsel0rPass")
    assert c.get("/api/v1/auth/admin/me").status_code == 200
    admin.patch(f"/api/v1/users/{r.json()['id']}", json={"is_active": False})
    assert c.get("/api/v1/auth/admin/me").status_code == 401

    admin.post("/api/v1/auth/admin/logout")
    assert admin.get("/api/v1/auth/admin/me").status_code == 401


def test_only_super_admin_manages_users(admin):
    admin.post("/api/v1/users", json={"name": "Asha", "email": "asha@example.org", "password": "Counsel0rPass", "role": "counsellor"})
    c = make_client()
    sign_in(c, "asha@example.org", "Counsel0rPass")
    assert c.get("/api/v1/users").status_code == 403
    assert c.post("/api/v1/users", json={"name": "X", "email": "x@example.org", "password": "Counsel0rPass"}).status_code == 403
    assert [u["name"] for u in c.get("/api/v1/users/counsellors").json()] == ["Asha"]


def test_weak_password_rejected(admin):
    r = admin.post("/api/v1/users", json={"name": "Weak", "email": "w@example.org", "password": "alllowercase1"})
    assert r.status_code == 422


def test_change_password_keeps_this_session_only(admin):
    other = make_client()
    assert other.post("/api/v1/auth/admin/login", json={"email": "boss@example.org", "password": "Sup3rSecret!pw"}).status_code == 200
    r = admin.post("/api/v1/auth/admin/password", json={"current_password": "wrong", "new_password": "N3wPassword!x"})
    assert r.status_code == 400
    r = admin.post("/api/v1/auth/admin/password", json={"current_password": "Sup3rSecret!pw", "new_password": "N3wPassword!x"})
    assert r.status_code == 204
    assert admin.get("/api/v1/auth/admin/me").status_code == 200
    assert other.get("/api/v1/auth/admin/me").status_code == 401  # the other device was signed out by the password change
