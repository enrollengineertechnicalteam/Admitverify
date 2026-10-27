from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All settings come from environment variables (or backend/.env)."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="AV_", extra="ignore")

    env: Literal["dev", "test", "staging", "prod"] = "dev"
    # AV_DATABASE_URL wins; the plain DATABASE_URL that Supabase, Render and Heroku-style hosts give you works as a fallback.
    database_url: str = Field(
        "postgresql+psycopg://admitverify:admitverify@localhost:5432/admitverify",
        validation_alias=AliasChoices("AV_DATABASE_URL", "DATABASE_URL"),
    )

    # Signing key for session cookies and challenge tokens. MUST be overridden outside dev.
    secret_key: str = "dev-only-change-me-0123456789abcdef0123456789abcdef"

    # Public URL of the web app, used to build invite links in emails.
    public_app_url: str = Field("http://localhost:3000", validation_alias=AliasChoices("PUBLIC_BASE_URL", "FRONTEND_URL", "AV_PUBLIC_APP_URL"))

    # Sessions
    admin_session_minutes: int = 30          # idle timeout, sliding (section 13.2)
    challenge_minutes: int = 5               # login -> 2FA step window
    cookie_secure: bool = False              # True behind HTTPS (staging/prod)
    # Take the client IP from cf-connecting-ip / X-Forwarded-For. Right behind Vercel, Render or Cloudflare; set false when
    # the API is reachable directly, because anyone can then send those headers.
    trust_proxy_headers: bool = True

    # Invites and OTP (FR-1.3, section 13.2)
    invite_valid_days: int = 7
    otp_valid_minutes: int = 10
    otp_max_attempts: int = 5
    otp_max_sends_per_window: int = 3
    otp_send_window_minutes: int = 15

    # Email
    email_backend: Literal["console", "smtp"] = "console"
    # Plain SMTP_* names (as in the deployment notes) work as well as the AV_ ones.
    # Empty host / port 0 mean "the default for the mode": Mailpit (mailpit:1025) when SMTP_USER is empty, Gmail (587) when it is set.
    smtp_host: str = Field("", validation_alias=AliasChoices("SMTP_HOST", "AV_SMTP_HOST"))
    smtp_port: int = Field(0, validation_alias=AliasChoices("SMTP_PORT", "AV_SMTP_PORT"))
    smtp_username: str = Field("", validation_alias=AliasChoices("SMTP_USER", "AV_SMTP_USERNAME"))
    smtp_password: str = Field("", validation_alias=AliasChoices("SMTP_PASSWORD", "AV_SMTP_PASSWORD"))
    # Send through a Google Apps Script web app instead of SMTP (see docs/gmail-webhook.gs). When the URL is set it wins over SMTP.
    gmail_webhook_url: str = Field("", validation_alias=AliasChoices("GMAIL_WEBHOOK_URL", "AV_GMAIL_WEBHOOK_URL"))
    gmail_webhook_secret: str = Field("", validation_alias=AliasChoices("GMAIL_WEBHOOK_SECRET", "AV_GMAIL_WEBHOOK_SECRET"))
    smtp_use_tls: bool = Field(True, validation_alias=AliasChoices("SMTP_USE_TLS", "AV_SMTP_USE_TLS"))  # STARTTLS when logging in on a port other than 465
    email_from: str = Field("", validation_alias=AliasChoices("SMTP_FROM_EMAIL", "AV_EMAIL_FROM"))  # empty: "EnrollEngineer <SMTP_USER>"
    org_name: str = "AdmitVerify"

    # Student portal: the emailed /portal/<token> link opens without the 6-digit code (demo default).
    # False: the student must also hold the session cookie from the /s/<token> code sign-in.
    direct_portal_access: bool = Field(True, validation_alias=AliasChoices("DIRECT_PORTAL_ACCESS", "AV_DIRECT_PORTAL_ACCESS"))

    # Documents and Groq vision extraction
    upload_dir: str = "uploads"
    max_upload_mb: int = 10
    groq_api_key: str = Field("", validation_alias=AliasChoices("GROQ_API_KEY", "AV_GROQ_API_KEY"))
    groq_model: str = Field("qwen/qwen3.8-27b", validation_alias=AliasChoices("GROQ_MODEL", "AV_GROQ_MODEL"))

    # Bootstrap super admin (used by `python -m app.seed`)
    superadmin_email: str = "admin@example.org"
    superadmin_password: str = "ChangeMe!2026"
    superadmin_name: str = "Super Admin"

    # CORS — only needed if the web app is served from a different origin than /api.
    cors_origins: list[str] = []

    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        """Hosts hand out postgres:// or postgresql://, which SQLAlchemy would send to psycopg2; this app ships psycopg 3."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+psycopg://" + v[len(prefix):]
        return v

    @property
    def is_dev(self) -> bool:
        return self.env in ("dev", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()
