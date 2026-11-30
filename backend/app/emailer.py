"""Outbound email: invite links and OTPs.

Backends:
  webhook  — GMAIL_WEBHOOK_URL: a Google Apps Script web app that sends the mail from your Gmail account
             (JSON in, JSON out; see docs/gmail-webhook.gs). Used whenever the URL is set.
  smtp     — Gmail (SMTP_USER + a 16-character app password; STARTTLS on 587, SSL on 465) in production,
             or the local Mailpit catcher when SMTP_USER is empty
  console  — prints to the log and keeps the last 50 messages in memory for the dev outbox

Every message gets an `email_message` row (FR-1.4). The body is never stored because an OTP
email body is a credential.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from collections import deque
from datetime import datetime, timezone
from email.message import EmailMessage as MimeMessage
from email.utils import make_msgid
from html import escape

import httpx

from .audit import audit
from .config import get_settings
from .db import SessionLocal
from .models import EmailMessage, EmailStatus

log = logging.getLogger("admitverify.email")

DEV_OUTBOX: deque[dict] = deque(maxlen=50)


def smtp_plan(s) -> dict:
    """Where and how to send. No SMTP_USER: the local Mailpit catcher, plain and without login. With SMTP_USER:
    Gmail unless a host is given, STARTTLS on 587 (SMTP_USE_TLS) or SSL on 465, logging in with the app password."""
    if not s.smtp_username:
        return {"host": s.smtp_host or "mailpit", "port": s.smtp_port or 1025, "ssl": False, "starttls": False, "login": None}
    port = s.smtp_port or 587
    return {
        "host": s.smtp_host or "smtp.gmail.com", "port": port, "ssl": port == 465, "starttls": port != 465 and s.smtp_use_tls,
        "login": (s.smtp_username, s.smtp_password.replace(" ", "")),  # Google shows app passwords in groups of four
    }


def _deliver_webhook(s, to: str, subject: str, text: str, html: str) -> None:
    """POST the message as JSON to the Apps Script web app and require a clear success reply, so a login page or an
    error never counts as sent. The secret is sent in the body (Apps Script cannot read headers) and never put in an error."""
    resp = httpx.post(
        s.gmail_webhook_url,
        json={"secret": s.gmail_webhook_secret, "to": to, "subject": subject, "text": text, "html": html, "from_name": "EnrollEngineer"},
        timeout=30,
        follow_redirects=True,  # Apps Script answers a POST with a redirect to the page holding the result
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"Mail webhook answered {resp.status_code}: {resp.text[:150]}")
    try:
        data = resp.json()
    except ValueError:
        if resp.text.strip().lower() in ("ok", "sent", "success", "true"):
            return
        raise RuntimeError("Mail webhook did not answer with JSON. Deploy the Apps Script web app with access set to 'Anyone'.") from None
    if isinstance(data, dict) and (data.get("ok") is False or data.get("error")):
        raise RuntimeError(f"Mail webhook refused the message: {str(data.get('error') or data)[:150]}")


def _deliver(to: str, subject: str, text: str, html: str) -> None:
    s = get_settings()
    if s.email_backend == "console":
        DEV_OUTBOX.appendleft(
            {"to": to, "subject": subject, "text": text, "html": html, "at": datetime.now(timezone.utc).isoformat()}
        )
        log.info("EMAIL (console) to=%s subject=%s\n%s", to, subject, text)
        return
    if s.gmail_webhook_url:
        return _deliver_webhook(s, to, subject, text, html)

    plan = smtp_plan(s)
    msg = MimeMessage()
    msg["From"] = s.email_from or (f"EnrollEngineer <{s.smtp_username}>" if s.smtp_username else "EnrollEngineer <no-reply@example.org>")
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid()
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    context = ssl.create_default_context()
    with (smtplib.SMTP_SSL(plan["host"], plan["port"], timeout=20, context=context) if plan["ssl"] else smtplib.SMTP(plan["host"], plan["port"], timeout=20)) as smtp:
        if plan["starttls"]:
            smtp.starttls(context=context)
        if plan["login"]:
            smtp.login(*plan["login"])
        smtp.send_message(msg)


def send_logged(message_id: str, text: str, html: str) -> None:
    """Background task: deliver and record the outcome on the email_message row."""
    db = SessionLocal()
    try:
        row = db.get(EmailMessage, message_id)
        if row is None:
            return
        try:
            _deliver(row.to_address, row.subject, text, html)
            row.status = EmailStatus.sent
            row.sent_at = datetime.now(timezone.utc)
        except Exception as exc:  # noqa: BLE001 — any SMTP failure is recorded, not raised
            log.exception("Email delivery failed for %s", row.to_address)
            row.status = EmailStatus.failed
            row.error = str(exc)[:500]
            audit(db, None, action="email.failed", actor_type="system", entity="student", entity_id=row.student_id,
                  detail={"kind": row.kind.value, "to": row.to_address, "error": row.error[:200]})
        db.commit()
    finally:
        db.close()


# ── templates ──

def _wrap(title: str, body_html: str, org: str | None = None) -> str:
    org = org or get_settings().org_name
    return f"""<!doctype html><html><body style="margin:0;background:#f3f5f9;font-family:Arial,Helvetica,sans-serif;color:#1a2233">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" style="max-width:520px;background:#ffffff;border:1px solid #d9dee8;border-radius:8px">
<tr><td style="padding:20px 24px;border-bottom:3px solid #213a6b;font-weight:bold;color:#213a6b">{escape(org)}</td></tr>
<tr><td style="padding:24px"><h1 style="font-size:20px;margin:0 0 12px">{title}</h1>{body_html}</td></tr>
</table></td></tr></table></body></html>"""


INVITE_SUBJECT = "EnrollEngineer - Complete Your Registration & Document Upload"
INVITE_SENTENCE = (
    "Your admission counsellor at EnrollEngineer has created your profile for document verification. "
    "Please use the button below to upload your required admission documents."
)


def invite_email(link: str, student_name: str = "") -> tuple[str, str, str]:
    url = escape(link)
    name = student_name.strip()
    greeting = f"Hello {name}," if name else "Hello,"
    text = (
        f"{greeting}\n\n"
        f"{INVITE_SENTENCE}\n\n"
        f"Upload your documents here: {link}\n\n"
        "If you have any questions or need help uploading your documents, reply to this email or contact your admission counsellor.\n"
    )
    html = _wrap(
        "Complete your registration",
        f"""<p>{escape(greeting)}</p>
<p>{escape(INVITE_SENTENCE)}</p>
<p style="margin:24px 0"><a href="{url}" style="background:#213a6b;color:#fff;padding:12px 20px;border-radius:6px;text-decoration:none;font-weight:bold;display:inline-block">Upload my documents</a></p>
<p style="color:#556074;font-size:13px;margin-top:24px">If you have any questions or need help uploading your documents, simply reply to this email or contact your admission counsellor.</p>""",
        org="EnrollEngineer",
    )
    return INVITE_SUBJECT, text, html


def otp_email(name: str, code: str, minutes: int) -> tuple[str, str, str]:
    subject = f"{code} is your sign-in code"
    text = f"Hello {name},\n\nYour sign-in code is {code}. It expires in {minutes} minutes.\nIf you did not ask for it, ignore this email.\n"
    html = _wrap(
        "Your sign-in code",
        f"""<p>Hello {escape(name)},</p>
<p style="font-size:30px;letter-spacing:6px;font-weight:bold;margin:16px 0">{code}</p>
<p style="color:#556074;font-size:13px">It expires in {minutes} minutes. If you did not ask for it, ignore this email.</p>""",
    )
    return subject, text, html
