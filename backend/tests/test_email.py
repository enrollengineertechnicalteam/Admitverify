from types import SimpleNamespace

from app import emailer
from app.config import get_settings

from .conftest import STUDENT, last_email, link_token, make_client, sign_in

SUBJECT = "EnrollEngineer - Complete Your Registration & Document Upload"
SENTENCE = "Complete your registeration with EnrollEngineer . Upload your Document in the link shared here"
URL = "http://localhost:3000/portal/"


def register(admin, **over):
    return admin.post("/api/v1/students", json={**STUDENT, **over})


def test_registration_emails_the_upload_link_to_the_student(admin):
    r = register(admin)
    assert r.status_code == 201
    mail = last_email("rahul@gmail.com")
    url = URL + link_token(mail)
    assert mail["subject"] == SUBJECT
    assert mail["text"].strip() == f"{SENTENCE}: {url}"
    assert r.json()["upload_url"] == url  # the admin gets the link even if the email never arrives
    assert admin.get(f"/api/v1/admin/students/{r.json()['id']}/upload-link").json()["url"] == url
    # the HTML version has the sentence, the link, and a button under it
    html = mail["html"]
    assert SENTENCE in html and html.count(f'href="{url}"') == 2 and "Upload my documents" in html


def test_send_invite_emails_the_same_link_again(admin):
    s = register(admin).json()
    first = last_email("rahul@gmail.com")
    r = admin.post(f"/api/v1/admin/students/{s['id']}/send-invite")
    assert r.status_code == 200 and r.json()["status"] == "sent" and r.json()["email"] == "rahul@gmail.com"
    second = last_email("rahul@gmail.com")
    assert second is not first and second["subject"] == SUBJECT and second["text"] == first["text"]  # same link, nothing rotated
    assert r.json()["url"] == URL + link_token(second) and SENTENCE in second["text"]

    detail = admin.get(f"/api/v1/students/{s['id']}").json()
    assert [(e["kind"], e["status"]) for e in detail["emails"]] == [("invite", "sent"), ("invite", "sent")]
    assert len(detail["invites"]) == 1 and any(a["action"] == "invite.emailed" for a in detail["activity"])
    assert make_client().get(f"/api/v1/portal/{link_token(first)}").status_code == 200


def test_send_invite_makes_a_new_link_when_none_is_live(admin):
    s = register(admin).json()
    old = link_token(last_email("rahul@gmail.com"))
    admin.post(f"/api/v1/students/{s['id']}/invite/revoke")
    assert make_client().get(f"/api/v1/portal/{old}").status_code == 410

    r = admin.post(f"/api/v1/admin/students/{s['id']}/send-invite")
    assert r.status_code == 200 and r.json()["status"] == "sent"
    new = link_token(last_email("rahul@gmail.com"))
    assert new != old and r.json()["url"] == URL + new
    assert make_client().get(f"/api/v1/portal/{new}").status_code == 200


def test_send_invite_is_scoped_to_the_students_counsellor(admin):
    s = register(admin).json()  # assigned to the super admin
    admin.post("/api/v1/users", json={"name": "Asha", "email": "asha@example.org", "password": "Counsel0rPass"})
    c = make_client()
    sign_in(c, "asha@example.org", "Counsel0rPass")
    assert c.post(f"/api/v1/admin/students/{s['id']}/send-invite").status_code == 404
    assert admin.post("/api/v1/admin/students/no-such-student/send-invite").status_code == 404
    assert make_client().post(f"/api/v1/admin/students/{s['id']}/send-invite").status_code == 401


def test_a_failing_smtp_does_not_break_registration_or_the_link(admin, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("Connection refused")

    monkeypatch.setattr(emailer, "_deliver", refuse)
    r = register(admin)
    assert r.status_code == 201 and r.json()["upload_url"].startswith(URL)
    detail = admin.get(f"/api/v1/students/{r.json()['id']}").json()
    assert detail["emails"][0]["status"] == "failed" and "Connection refused" in detail["emails"][0]["error"]
    assert any(a["action"] == "email.failed" and "Connection refused" in a["detail_json"]["error"] for a in detail["activity"])

    sent = admin.post(f"/api/v1/admin/students/{r.json()['id']}/send-invite")
    assert sent.status_code == 200 and sent.json()["status"] == "failed" and "Connection refused" in sent.json()["error"]
    assert make_client().get(f"/api/v1/portal/{r.json()['upload_url'].rsplit('/', 1)[1]}").status_code == 200  # the link works regardless


# -- which SMTP server is used --

def conf(**over):
    return SimpleNamespace(**{"smtp_host": "", "smtp_port": 0, "smtp_username": "", "smtp_password": "", "smtp_use_tls": True, **over})


def test_without_smtp_user_it_uses_mailpit():
    assert emailer.smtp_plan(conf()) == {"host": "mailpit", "port": 1025, "ssl": False, "starttls": False, "login": None}
    # a leftover password alone does not switch it to Gmail
    assert emailer.smtp_plan(conf(smtp_password="abcd efgh ijkl mnop"))["login"] is None


def test_with_smtp_user_it_uses_gmail_with_starttls_and_a_clean_app_password():
    plan = emailer.smtp_plan(conf(smtp_username="school@gmail.com", smtp_password="abcd efgh ijkl mnop"))
    assert plan == {"host": "smtp.gmail.com", "port": 587, "ssl": False, "starttls": True, "login": ("school@gmail.com", "abcdefghijklmnop")}


def test_port_465_uses_ssl_and_explicit_settings_win():
    plan = emailer.smtp_plan(conf(smtp_username="u@gmail.com", smtp_password="pw", smtp_port=465))
    assert (plan["host"], plan["port"], plan["ssl"], plan["starttls"]) == ("smtp.gmail.com", 465, True, False)
    custom = emailer.smtp_plan(conf(smtp_username="u", smtp_password="pw", smtp_host="smtp.office365.com", smtp_use_tls=False))
    assert (custom["host"], custom["port"], custom["starttls"]) == ("smtp.office365.com", 587, False)


def fake_smtp(monkeypatch, calls):
    class Plain:
        kind = "SMTP"

        def __init__(self, host, port, timeout=None, context=None):
            calls.append((self.kind, host, port))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            calls.append(("starttls",))

        def login(self, user, password):
            calls.append(("login", user, password))

        def send_message(self, msg):
            calls.append(("send", msg["From"], msg["To"], msg["Subject"]))

    class Ssl(Plain):
        kind = "SMTP_SSL"

    monkeypatch.setattr(emailer.smtplib, "SMTP", Plain)
    monkeypatch.setattr(emailer.smtplib, "SMTP_SSL", Ssl)


def configure(monkeypatch, **values):
    s = get_settings()
    for k, v in {"email_backend": "smtp", "smtp_host": "", "smtp_port": 0, "smtp_username": "", "smtp_password": "", "email_from": "", **values}.items():
        monkeypatch.setattr(s, k, v)


def test_delivery_through_gmail_starttls(monkeypatch):
    calls = []
    fake_smtp(monkeypatch, calls)
    configure(monkeypatch, smtp_username="school@gmail.com", smtp_password="abcd efgh ijkl mnop")
    emailer._deliver("rahul@gmail.com", SUBJECT, "text", "<p>html</p>")
    assert calls == [("SMTP", "smtp.gmail.com", 587), ("starttls",), ("login", "school@gmail.com", "abcdefghijklmnop"),
                     ("send", "EnrollEngineer <school@gmail.com>", "rahul@gmail.com", SUBJECT)]


def test_delivery_through_gmail_ssl_on_465(monkeypatch):
    calls = []
    fake_smtp(monkeypatch, calls)
    configure(monkeypatch, smtp_username="school@gmail.com", smtp_password="pw", smtp_port=465, email_from="Admissions <admissions@example.org>")
    emailer._deliver("rahul@gmail.com", SUBJECT, "text", "<p>html</p>")
    assert calls == [("SMTP_SSL", "smtp.gmail.com", 465), ("login", "school@gmail.com", "pw"),
                     ("send", "Admissions <admissions@example.org>", "rahul@gmail.com", SUBJECT)]


def test_delivery_without_smtp_user_goes_to_mailpit_without_login(monkeypatch):
    calls = []
    fake_smtp(monkeypatch, calls)
    configure(monkeypatch)
    emailer._deliver("rahul@gmail.com", SUBJECT, "text", "<p>html</p>")
    assert calls == [("SMTP", "mailpit", 1025), ("send", "EnrollEngineer <no-reply@example.org>", "rahul@gmail.com", SUBJECT)]
