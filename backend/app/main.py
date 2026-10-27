import logging

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .config import get_settings
from .deps import csrf_guard
from .emailer import DEV_OUTBOX
from .routers import admin_verify, auth_admin, portal, portal_docs, reference, students, users

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

settings = get_settings()
API = "/api/v1"

if not settings.is_dev and (settings.secret_key.startswith("dev-only") or len(settings.secret_key) < 32):
    raise RuntimeError("Set AV_SECRET_KEY to a random value of 32+ characters before running outside dev.")
if not settings.is_dev and not settings.cookie_secure:
    logging.getLogger("admitverify").warning("AV_COOKIE_SECURE is false outside dev; session cookies will be sent over plain HTTP.")

app = FastAPI(
    title="AdmitVerify API",
    version="0.1.0",
    description="Admin sign-in with 2FA, student registration and invites, direct-upload portal, AI extraction and rule verification.",
    docs_url=f"{API}/docs" if settings.is_dev else None,  # no API map on a public deployment
    openapi_url=f"{API}/openapi.json" if settings.is_dev else None,
    redoc_url=None,
)

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

guard = [Depends(csrf_guard)]
for r in (auth_admin.router, users.router, students.router, admin_verify.router, portal.router, portal_docs.router, reference.router):
    app.include_router(r, prefix=API, dependencies=guard)


@app.get(f"{API}/health", tags=["ops"])
def health():
    return {"ok": True, "env": settings.env}


if settings.is_dev:

    @app.get(f"{API}/dev/outbox", tags=["ops"])
    def dev_outbox():
        """Emails captured by the console backend, so the flow can be demoed without SMTP. Dev only."""
        if settings.email_backend != "console":
            raise HTTPException(404)
        return list(DEV_OUTBOX)
