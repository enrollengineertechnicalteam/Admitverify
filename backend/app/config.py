from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All settings come from environment variables (or backend/.env)."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="AV_", extra="ignore")

    env: Literal["dev", "test", "staging", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://admitverify:admitverify@localhost:5432/admitverify"

    # Signing key for session cookies and challenge tokens. MUST be overridden outside dev.
    secret_key: str = "dev-only-change-me-0123456789abcdef0123456789abcdef"

    # Public URL of the web app, used to build invite links in emails.
    public_app_url: str = "http://localhost:3000"

    # Sessions
    admin_session_minutes: int = 30          # idle timeout, sliding (section 13.2)
    challenge_minutes: int = 5               # login -> 2FA step window
    cookie_secure: bool = False              # True behind HTTPS (staging/prod)

    # Invites and OTP (FR-1.3, section 13.2)
    invite_valid_days: int = 7
    otp_valid_minutes: int = 10
    otp_max_attempts: int = 5
    otp_max_sends_per_window: int = 3
    otp_send_window_minutes: int = 15

    # Email
    email_backend: Literal["console", "smtp"] = "console"
    # Plain SMTP_* names (as in the deployment notes) work as well as the AV_ ones.
    smtp_host: str = Field("smtp.gmail.com", validation_alias=AliasChoices("SMTP_HOST", "AV_SMTP_HOST"))
    smtp_port: int = Field(587, validation_alias=AliasChoices("SMTP_PORT", "AV_SMTP_PORT"))
    smtp_username: str = Field("", validation_alias=AliasChoices("SMTP_USER", "AV_SMTP_USERNAME"))
    smtp_password: str = Field("", validation_alias=AliasChoices("SMTP_PASSWORD", "AV_SMTP_PASSWORD"))
    smtp_use_tls: bool = True
    email_from: str = "AdmitVerify <no-reply@example.org>"
    org_name: str = "AdmitVerify"

    # Student portal: the emailed /portal/<token> link opens without the 6-digit code (demo default).
    # False: the student must also hold the session cookie from the /s/<token> code sign-in.
    direct_portal_access: bool = Field(True, validation_alias=AliasChoices("DIRECT_PORTAL_ACCESS", "AV_DIRECT_PORTAL_ACCESS"))

    # Documents and Gemini extraction
    upload_dir: str = "uploads"
    max_upload_mb: int = 10
    gemini_api_key: str = Field("", validation_alias=AliasChoices("GEMINI_API_KEY", "AV_GEMINI_API_KEY"))
    gemini_model: str = Field("gemini-2.5-flash", validation_alias=AliasChoices("GEMINI_MODEL", "AV_GEMINI_MODEL"))

    # Bootstrap super admin (used by `python -m app.seed`)
    superadmin_email: str = "admin@example.org"
    superadmin_password: str = "ChangeMe!2026"
    superadmin_name: str = "Super Admin"

    # CORS — only needed if the web app is served from a different origin than /api.
    cors_origins: list[str] = []

    @property
    def is_dev(self) -> bool:
        return self.env in ("dev", "test")


@lru_cache
def get_settings() -> Settings:
    return Settings()
