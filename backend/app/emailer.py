"""Outbound email: invite links and OTPs.

Backends:
  smtp     — the NGO's Gmail / Workspace account with an app password (prod), or Mailpit (docker dev)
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

from .config import get_settings
from .db import SessionLocal
from .models import EmailMessage, EmailStatus

log = logging.getLogger("admitverify.email")

DEV_OUTBOX: deque[dict] = deque(maxlen=50)


def _deliver(to: str, subject: str, text: str, html: str) -> None:
    s = get_settings()
    if s.email_backend == "console":
        DEV_OUTBOX.appendleft(
            {"to": to, "subject": subject, "text": text, "at": datetime.now(timezone.utc).isoformat()}
        )
        log.info("EMAIL (console) to=%s subject=%s\n%s", to, subject, text)
        return

    msg = MimeMessage()
    msg["From"] = s.email_from
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid()
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        if s.smtp_use_tls:
            smtp.starttls(context=ssl.create_default_context())
        if s.smtp_username:
            smtp.login(s.smtp_username, s.smtp_password)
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
        db.commit()
    finally:
        db.close()


# ── templates ──

def _wrap(title: str, body_html: str) -> str:
    org = get_settings().org_name
    return f"""<!doctype html><html><body style="margin:0;background:#f3f5f9;font-family:Arial,Helvetica,sans-serif;color:#1a2233">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" style="max-width:520px;background:#ffffff;border:1px solid #d9dee8;border-radius:8px">
<tr><td style="padding:20px 24px;border-bottom:3px solid #213a6b;font-weight:bold;color:#213a6b">{escape(org)}</td></tr>
<tr><td style="padding:24px"><h1 style="font-size:20px;margin:0 0 12px">{title}</h1>{body_html}</td></tr>
</table></td></tr></table></body></html>"""


def invite_email(name: str, registration_id: str, link: str, expires: datetime) -> tuple[str, str, str]:
    org = get_settings().org_name
    exp = expires.astimezone().strftime("%d %b %Y")
    subject = f"Upload your admission documents — {registration_id}"
    text = (
        f"Hello {name},\n\n"
        f"Your counsellor at {org} has registered you for document pre-verification.\n"
        f"Registration ID: {registration_id}\n\n"
        f"Open this link to start. We will email you a 6-digit code to confirm it is you:\n{link}\n\n"
        f"The link works until {exp}. Do not forward it.\n"
    )
    html = _wrap(
        "Upload your admission documents",
        f"""<p>Hello {escape(name)},</p>
<p>Your counsellor has registered you for document pre-verification.</p>
<p style="font-size:15px">Registration ID: <strong>{registration_id}</strong></p>
<p style="margin:24px 0"><a href="{escape(link)}" style="background:#213a6b;color:#fff;padding:12px 20px;border-radius:6px;text-decoration:none;font-weight:bold">Open my upload page</a></p>
<p style="color:#556074;font-size:13px">We will email you a 6-digit code to confirm it is you. The link works until {exp}. Do not forward it.</p>""",
    )
    return subject, text, html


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
