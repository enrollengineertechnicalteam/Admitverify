from functools import lru_cache
from typing import Literal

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
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    email_from: str = "AdmitVerify <no-reply@example.org>"
    org_name: str = "AdmitVerify"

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
